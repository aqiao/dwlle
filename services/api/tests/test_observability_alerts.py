import io
import json
from datetime import UTC, datetime
from urllib.request import Request

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.clients.kubernetes_metrics import (
    HTTPKubernetesMetricsProvider,
    get_kubernetes_metrics_provider,
)
from app.models.identity import AuditEvent, Role
from app.models.observability import Alert
from app.models.quality import QualityResult
from app.models.run import Run
from app.services.kubernetes_metrics import KubernetesMetrics
from tests.conftest import auth_headers
from tests.test_auth import grant_workspace_role
from tests.test_data_assets import create_asset, create_workspace
from tests.test_runs import create_published_workflow


class FakeKubernetesMetricsProvider:
    def __init__(self, cpu_percent: float = 10.0, memory_percent: float = 20.0) -> None:
        self.metrics = KubernetesMetrics(
            cpu_percent=cpu_percent,
            memory_percent=memory_percent,
        )
        self.namespaces: list[str] = []

    def get_environment_metrics(self, namespace: str) -> KubernetesMetrics:
        self.namespaces.append(namespace)
        return self.metrics


@pytest.fixture()
def metrics_provider(client: TestClient) -> FakeKubernetesMetricsProvider:
    provider = FakeKubernetesMetricsProvider()
    client.app.dependency_overrides[get_kubernetes_metrics_provider] = lambda: provider
    return provider


def infrastructure_payload(**overrides: object) -> dict[str, object]:
    payload: dict[str, object] = {
        "namespace": "tenant-a-development",
        "cpu_threshold_percent": 80.0,
        "memory_threshold_percent": 75.0,
        "run_duration_threshold_seconds": 3600,
        "row_count_threshold": 100,
    }
    payload.update(overrides)
    return payload


def put_infrastructure_binding(
    client: TestClient,
    workspace_id: int,
    *,
    environment: str = "development",
    subject: str = "tenant-a-admin",
    **overrides: object,
) -> dict[str, object]:
    response = client.put(
        f"/api/v1/workspaces/{workspace_id}/infrastructure-bindings/{environment}",
        headers=auth_headers(subject),
        json=infrastructure_payload(**overrides),
    )
    assert response.status_code == 200
    return response.json()


def evaluate(
    client: TestClient,
    workspace_id: int,
    *,
    environment: str = "development",
    subject: str = "tenant-a-admin",
) -> list[dict[str, object]]:
    response = client.post(
        "/api/v1/alerts/evaluate",
        headers=auth_headers(subject),
        json={"workspace_id": workspace_id, "environment": environment},
    )
    assert response.status_code == 200
    return response.json()


def add_run(
    db: Session,
    *,
    workspace_id: int,
    workflow_id: int,
    workflow_version_id: int,
    status: str,
    started_at: datetime | None = None,
    finished_at: datetime | None = None,
) -> Run:
    run = Run(
        tenant_id="tenant-a",
        workspace_id=workspace_id,
        workflow_id=workflow_id,
        workflow_version_id=workflow_version_id,
        status=status,
        started_at=started_at,
        finished_at=finished_at,
    )
    db.add(run)
    db.commit()
    db.refresh(run)
    return run


@pytest.mark.parametrize(
    ("cpu_percent", "memory_percent", "expected_type"),
    [(91.0, 20.0, "cpu"), (20.0, 88.0, "memory")],
)
def test_injected_cpu_and_memory_faults_create_idempotent_alerts(
    client: TestClient,
    metrics_provider: FakeKubernetesMetricsProvider,
    cpu_percent: float,
    memory_percent: float,
    expected_type: str,
) -> None:
    workspace_id = create_workspace(client)
    put_infrastructure_binding(client, workspace_id)
    metrics_provider.metrics = KubernetesMetrics(
        cpu_percent=cpu_percent,
        memory_percent=memory_percent,
    )

    first = evaluate(client, workspace_id)
    second = evaluate(client, workspace_id)
    listed = client.get(
        "/api/v1/alerts",
        headers=auth_headers(),
        params={"workspace_id": workspace_id, "environment": "development"},
    )

    assert [alert["alert_type"] for alert in first] == [expected_type]
    assert [alert["id"] for alert in second] == [first[0]["id"]]
    assert first[0]["observed_value"] == (cpu_percent if expected_type == "cpu" else memory_percent)
    assert metrics_provider.namespaces == ["tenant-a-development"] * 2
    assert listed.status_code == 200
    assert len(listed.json()) == 1


def test_failed_and_long_runs_create_alerts_linked_to_run_ids(
    client: TestClient,
    db_session: Session,
    metrics_provider: FakeKubernetesMetricsProvider,
) -> None:
    workspace_id, workflow_id, version_id = create_published_workflow(client)
    put_infrastructure_binding(client, workspace_id, run_duration_threshold_seconds=60)
    failed = add_run(
        db_session,
        workspace_id=workspace_id,
        workflow_id=workflow_id,
        workflow_version_id=version_id,
        status="failed",
        started_at=datetime(2026, 11, 30, 10, 0, tzinfo=UTC),
        finished_at=datetime(2026, 11, 30, 10, 0, 30, tzinfo=UTC),
    )
    long_run = add_run(
        db_session,
        workspace_id=workspace_id,
        workflow_id=workflow_id,
        workflow_version_id=version_id,
        status="succeeded",
        started_at=datetime(2026, 11, 30, 10, 0, tzinfo=UTC),
        finished_at=datetime(2026, 11, 30, 10, 2, tzinfo=UTC),
    )

    alerts = evaluate(client, workspace_id)
    repeated = evaluate(client, workspace_id)

    by_type = {alert["alert_type"]: alert for alert in alerts}
    assert set(by_type) == {"run_failed", "run_duration"}
    assert by_type["run_failed"]["run_id"] == failed.id
    assert by_type["run_duration"]["run_id"] == long_run.id
    assert by_type["run_duration"]["observed_value"] == 120.0
    assert {alert["id"] for alert in repeated} == {alert["id"] for alert in alerts}
    assert db_session.scalar(select(func.count()).select_from(Alert)) == 2


def test_row_count_quality_observation_creates_run_linked_alert(
    client: TestClient,
    db_session: Session,
    metrics_provider: FakeKubernetesMetricsProvider,
) -> None:
    workspace_id, workflow_id, version_id = create_published_workflow(client)
    put_infrastructure_binding(client, workspace_id, row_count_threshold=10)
    asset = create_asset(client, workspace_id)
    run = add_run(
        db_session,
        workspace_id=workspace_id,
        workflow_id=workflow_id,
        workflow_version_id=version_id,
        status="succeeded",
    )
    result = QualityResult(
        run_id=run.id,
        node_id="quality-1",
        rule="row_count",
        dataset_asset_id=asset["id"],
        status="passed",
        observed_value="5",
    )
    db_session.add(result)
    db_session.commit()
    db_session.refresh(result)

    alerts = evaluate(client, workspace_id)

    assert len(alerts) == 1
    alert = alerts[0]
    assert alert["alert_type"] == "row_count"
    assert alert["run_id"] == run.id
    assert alert["quality_result_id"] == result.id
    assert alert["dataset_asset_id"] == asset["id"]
    assert alert["observed_value"] == 5.0
    assert alert["threshold_value"] == 10.0


def test_missing_numeric_row_count_observation_is_not_fabricated(
    client: TestClient,
    db_session: Session,
    metrics_provider: FakeKubernetesMetricsProvider,
) -> None:
    workspace_id, workflow_id, version_id = create_published_workflow(client)
    put_infrastructure_binding(client, workspace_id)
    asset = create_asset(client, workspace_id)
    run = add_run(
        db_session,
        workspace_id=workspace_id,
        workflow_id=workflow_id,
        workflow_version_id=version_id,
        status="succeeded",
    )
    db_session.add(
        QualityResult(
            run_id=run.id,
            node_id="quality-1",
            rule="row_count",
            dataset_asset_id=asset["id"],
            status="failed",
            observed_value="unavailable",
        )
    )
    db_session.commit()

    assert evaluate(client, workspace_id) == []
    assert db_session.scalar(select(func.count()).select_from(Alert)) == 0


def test_binding_requires_admin_and_supports_workspace_environments(
    client: TestClient, db_session: Session
) -> None:
    workspace_id = create_workspace(client)
    grant_workspace_role(db_session, "tenant-a-developer", workspace_id, Role.DEVELOPER)
    grant_workspace_role(db_session, "tenant-a-viewer", workspace_id, Role.VIEWER)

    denied = client.put(
        f"/api/v1/workspaces/{workspace_id}/infrastructure-bindings/test",
        headers=auth_headers("tenant-a-developer"),
        json=infrastructure_payload(namespace="tenant-a-test"),
    )
    created = put_infrastructure_binding(
        client,
        workspace_id,
        environment="test",
        namespace="tenant-a-test",
        cpu_threshold_percent=70,
    )
    updated = put_infrastructure_binding(
        client,
        workspace_id,
        environment="test",
        namespace="tenant-a-test",
        cpu_threshold_percent=65,
    )
    read = client.get(
        f"/api/v1/workspaces/{workspace_id}/infrastructure-bindings/test",
        headers=auth_headers("tenant-a-viewer"),
    )

    assert denied.status_code == 403
    assert updated["id"] == created["id"]
    assert updated["cpu_threshold_percent"] == 65.0
    assert read.status_code == 200
    assert read.json()["environment"] == "test"
    assert read.json()["namespace"] == "tenant-a-test"


def test_alert_tenant_isolation_rbac_and_audit(
    client: TestClient,
    db_session: Session,
    metrics_provider: FakeKubernetesMetricsProvider,
) -> None:
    workspace_a = create_workspace(client)
    workspace_b = create_workspace(client, "tenant-b", "tenant-b-retail")
    put_infrastructure_binding(client, workspace_a)
    put_infrastructure_binding(
        client,
        workspace_b,
        subject="tenant-b-admin",
        namespace="tenant-b-development",
    )
    metrics_provider.metrics = KubernetesMetrics(cpu_percent=95, memory_percent=10)
    evaluate(client, workspace_a)
    grant_workspace_role(db_session, "tenant-a-developer", workspace_a, Role.DEVELOPER)
    grant_workspace_role(db_session, "tenant-a-viewer", workspace_a, Role.VIEWER)

    cross_tenant_list = client.get(
        "/api/v1/alerts",
        headers=auth_headers("tenant-b-admin"),
        params={"workspace_id": workspace_a},
    )
    cross_tenant_evaluate = client.post(
        "/api/v1/alerts/evaluate",
        headers=auth_headers("tenant-b-admin"),
        json={"workspace_id": workspace_a},
    )
    viewer_evaluate = client.post(
        "/api/v1/alerts/evaluate",
        headers=auth_headers("tenant-a-viewer"),
        json={"workspace_id": workspace_a},
    )
    developer_evaluate = client.post(
        "/api/v1/alerts/evaluate",
        headers=auth_headers("tenant-a-developer"),
        json={"workspace_id": workspace_a},
    )
    tenant_b_list = client.get(
        "/api/v1/alerts",
        headers=auth_headers("tenant-b-admin"),
        params={"workspace_id": workspace_b},
    )

    assert cross_tenant_list.status_code == 403
    assert cross_tenant_evaluate.status_code == 403
    assert viewer_evaluate.status_code == 403
    assert developer_evaluate.status_code == 200
    assert tenant_b_list.status_code == 200
    assert tenant_b_list.json() == []
    events = list(db_session.scalars(select(AuditEvent).order_by(AuditEvent.id)).all())
    assert any(
        event.action == "infrastructure_binding.upsert"
        and event.workspace_id == workspace_a
        and event.outcome == "success"
        for event in events
    )
    assert sum(event.action == "alert.evaluate" for event in events) == 2
    denied_events = [
        event
        for event in events
        if event.action == "workspace.access" and event.outcome == "denied"
    ]
    assert len(denied_events) == 3


def test_standard_library_metrics_provider_uses_configured_url_and_token(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, object] = {}

    def fake_urlopen(request: Request, timeout: float) -> io.BytesIO:
        captured["url"] = request.full_url
        captured["authorization"] = request.get_header("Authorization")
        captured["timeout"] = timeout
        return io.BytesIO(json.dumps({"cpu_percent": 42, "memory_percent": 43}).encode())

    monkeypatch.setattr("app.clients.kubernetes_metrics.urlopen", fake_urlopen)
    provider = HTTPKubernetesMetricsProvider(
        url_template="https://metrics.internal/api/environments/{namespace}",
        token="injected-token",
        timeout_seconds=3,
    )

    metrics = provider.get_environment_metrics("tenant-a/development")

    assert metrics == KubernetesMetrics(cpu_percent=42, memory_percent=43)
    assert captured == {
        "url": "https://metrics.internal/api/environments/tenant-a%2Fdevelopment",
        "authorization": "Bearer injected-token",
        "timeout": 3,
    }
