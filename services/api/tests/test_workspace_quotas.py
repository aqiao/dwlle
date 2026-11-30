from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.api.v1.queries import get_query_service
from app.models.identity import Role
from app.models.query import QueryColumn, TrinoResult
from app.models.run import Run
from app.models.workspace import Workspace
from app.services.query import QueryService
from tests.conftest import auth_headers
from tests.test_auth import grant_workspace_role
from tests.test_data_assets import create_workspace
from tests.test_queries import query_payload
from tests.test_runs import create_published_workflow


def quota_payload(**overrides: int) -> dict[str, int]:
    payload = {
        "max_concurrent_runs": 5,
        "query_timeout_seconds": 30,
        "max_result_rows": 1000,
        "max_scan_bytes": 10 * 1024**3,
    }
    payload.update(overrides)
    return payload


def set_quota(client: TestClient, workspace_id: int, **overrides: int) -> None:
    response = client.put(
        f"/api/v1/workspaces/{workspace_id}/quota",
        headers=auth_headers(),
        json=quota_payload(**overrides),
    )
    assert response.status_code == 200


class QuotaTrinoClient:
    def __init__(self) -> None:
        self.result = TrinoResult(
            query_id="quota-query",
            columns=[QueryColumn(name="id", type="integer")],
            rows=[[1], [2], [3]],
            scan_bytes=100,
        )
        self.calls: list[dict[str, object]] = []

    def execute(
        self,
        sql: str,
        *,
        max_rows: int,
        timeout_seconds: float,
        workspace_id: int,
        environment: str,
    ) -> TrinoResult:
        self.calls.append(
            {
                "max_rows": max_rows,
                "timeout_seconds": timeout_seconds,
                "workspace_id": workspace_id,
                "environment": environment,
            }
        )
        return self.result


def use_quota_trino(client: TestClient) -> QuotaTrinoClient:
    fake = QuotaTrinoClient()
    service = QueryService(fake, timeout_seconds=30)
    client.app.dependency_overrides[get_query_service] = lambda: service
    return fake


def test_workspace_quota_defaults_update_and_legacy_backfill(
    client: TestClient, db_session: Session
) -> None:
    workspace_id = create_workspace(client)
    response = client.get(
        f"/api/v1/workspaces/{workspace_id}/quota", headers=auth_headers()
    )
    assert response.status_code == 200
    assert response.json() == {"workspace_id": workspace_id, **quota_payload()}

    updated = client.put(
        f"/api/v1/workspaces/{workspace_id}/quota",
        headers=auth_headers(),
        json=quota_payload(
            max_concurrent_runs=2,
            query_timeout_seconds=10,
            max_result_rows=50,
            max_scan_bytes=1024,
        ),
    )
    assert updated.status_code == 200
    assert updated.json()["max_concurrent_runs"] == 2
    assert updated.json()["query_timeout_seconds"] == 10
    assert updated.json()["max_result_rows"] == 50
    assert updated.json()["max_scan_bytes"] == 1024

    legacy = Workspace(tenant_id="tenant-a", workspace_key="legacy", name="Legacy")
    db_session.add(legacy)
    db_session.commit()
    legacy_response = client.get(
        f"/api/v1/workspaces/{legacy.id}/quota", headers=auth_headers()
    )
    assert legacy_response.status_code == 200
    assert legacy_response.json() == {"workspace_id": legacy.id, **quota_payload()}


def test_quota_update_requires_admin_and_is_tenant_isolated(
    client: TestClient, db_session: Session
) -> None:
    workspace_a = create_workspace(client)
    workspace_b = create_workspace(client, "tenant-b", "tenant-b-retail")
    grant_workspace_role(db_session, "tenant-a-developer", workspace_a, Role.DEVELOPER)

    developer_update = client.put(
        f"/api/v1/workspaces/{workspace_a}/quota",
        headers=auth_headers("tenant-a-developer"),
        json=quota_payload(max_concurrent_runs=1),
    )
    cross_tenant_update = client.put(
        f"/api/v1/workspaces/{workspace_a}/quota",
        headers=auth_headers("tenant-b-admin"),
        json=quota_payload(max_concurrent_runs=1),
    )
    cross_tenant_read = client.get(
        f"/api/v1/workspaces/{workspace_a}/quota",
        headers=auth_headers("tenant-b-admin"),
    )
    set_quota(client, workspace_a, max_concurrent_runs=1)
    workspace_b_quota = client.get(
        f"/api/v1/workspaces/{workspace_b}/quota",
        headers=auth_headers("tenant-b-admin"),
    )

    assert developer_update.status_code == 403
    assert cross_tenant_update.status_code == 403
    assert cross_tenant_read.status_code == 403
    assert workspace_b_quota.status_code == 200
    assert workspace_b_quota.json()["max_concurrent_runs"] == 5


def test_run_concurrency_quota_releases_and_does_not_cross_tenants(
    client: TestClient, db_session: Session
) -> None:
    workspace_a, workflow_a, _ = create_published_workflow(client)
    set_quota(client, workspace_a, max_concurrent_runs=1)

    first = client.post(f"/api/v1/workflows/{workflow_a}/runs", headers=auth_headers())
    limited = client.post(f"/api/v1/workflows/{workflow_a}/runs", headers=auth_headers())
    assert first.status_code == 201
    assert limited.status_code == 429
    assert limited.json()["detail"] == "Workspace concurrent run quota exceeded"

    _, workflow_b, _ = create_published_workflow(client, "tenant-b")
    tenant_b_run = client.post(
        f"/api/v1/workflows/{workflow_b}/runs", headers=auth_headers("tenant-b-admin")
    )
    assert tenant_b_run.status_code == 201

    run = db_session.get(Run, first.json()["id"])
    assert run is not None
    run.status = "succeeded"
    db_session.commit()
    after_completion = client.post(
        f"/api/v1/workflows/{workflow_a}/runs", headers=auth_headers()
    )
    assert after_completion.status_code == 201


def test_query_uses_workspace_timeout_and_result_limits(client: TestClient) -> None:
    workspace_id = create_workspace(client)
    set_quota(
        client,
        workspace_id,
        query_timeout_seconds=1,
        max_result_rows=2,
        max_scan_bytes=100,
    )
    fake = use_quota_trino(client)

    response = client.post(
        "/api/v1/queries", headers=auth_headers(), json=query_payload(workspace_id)
    )

    assert response.status_code == 200
    assert response.json()["status"] == "succeeded"
    assert response.json()["rows"] == [[1], [2]]
    assert fake.calls[0]["timeout_seconds"] == 1
    assert fake.calls[0]["max_rows"] == 2


def test_query_scan_quota_is_an_honest_post_query_failure(client: TestClient) -> None:
    workspace_id = create_workspace(client)
    set_quota(client, workspace_id, max_scan_bytes=99)
    fake = use_quota_trino(client)

    response = client.post(
        "/api/v1/queries", headers=auth_headers(), json=query_payload(workspace_id)
    )

    assert response.status_code == 200
    assert response.json()["status"] == "failed"
    assert response.json()["error_summary"] == (
        "Workspace scan byte quota exceeded after query execution"
    )
    assert response.json()["rows"] == []
    assert len(fake.calls) == 1


def test_query_without_available_scan_stats_does_not_fabricate_enforcement(
    client: TestClient,
) -> None:
    workspace_id = create_workspace(client)
    set_quota(client, workspace_id, max_scan_bytes=1)
    fake = use_quota_trino(client)
    fake.result = TrinoResult(
        query_id="quota-query",
        columns=[QueryColumn(name="id", type="integer")],
        rows=[[1]],
        scan_bytes=None,
    )

    response = client.post(
        "/api/v1/queries", headers=auth_headers(), json=query_payload(workspace_id)
    )

    assert response.status_code == 200
    assert response.json()["status"] == "succeeded"
