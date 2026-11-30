from datetime import UTC, datetime

from fastapi.testclient import TestClient

from app.clients.dolphinscheduler import (
    DolphinSchedulerUnavailableError,
    DSRunSnapshot,
    get_dolphinscheduler_client,
)
from tests.conftest import FakeDolphinScheduler, auth_headers
from tests.test_runs import create_published_workflow


def test_sync_failed_run_and_rule_diagnosis_redacts_evidence(
    client: TestClient, ds_client: FakeDolphinScheduler
) -> None:
    _, workflow_id, _ = create_published_workflow(client)
    run_response = client.post(f"/api/v1/workflows/{workflow_id}/runs", headers=auth_headers())
    run_id = run_response.json()["id"]
    ds_client.snapshots["1"] = DSRunSnapshot(
        external_run_id="1",
        external_workflow_code=1001,
        status="failed",
        started_at=datetime(2026, 11, 27, 10, 0, tzinfo=UTC),
        finished_at=datetime(2026, 11, 27, 10, 1, tzinfo=UTC),
        error_summary=(
            "Trino SQL syntax error password=do-not-return "
            "Authorization: Bearer do-not-return-either"
        ),
    )

    sync_response = client.post(f"/api/v1/runs/{run_id}/sync", headers=auth_headers())

    assert sync_response.status_code == 200
    synced = sync_response.json()
    assert synced["status"] == "failed"
    assert synced["finished_at"] is not None
    assert "do-not-return" not in synced["error_summary"]
    diagnosis_response = client.get(f"/api/v1/runs/{run_id}/diagnosis", headers=auth_headers())
    assert diagnosis_response.status_code == 200
    diagnosis = diagnosis_response.json()
    assert {
        "summary",
        "category",
        "evidence",
        "suggestions",
        "source",
    } <= set(diagnosis)
    assert diagnosis["summary"] == "DS 执行失败：SQL 错误"
    assert diagnosis["category"] == "execution_error"
    assert diagnosis["source"] == "rule"
    assert diagnosis["suggestions"] == ["检查 SQL、DataAssetBinding 和数据平面连接"]
    assert "password=[REDACTED]" in diagnosis["evidence"][0]
    assert "do-not-return" not in diagnosis_response.text


def test_sync_requires_external_instance(client: TestClient) -> None:
    _, workflow_id, _ = create_published_workflow(client)
    run_response = client.post(f"/api/v1/workflows/{workflow_id}/runs", headers=auth_headers())
    run_id = run_response.json()["id"]

    diagnosis = client.get(f"/api/v1/runs/{run_id}/diagnosis", headers=auth_headers())

    assert diagnosis.status_code == 409
    assert diagnosis.json()["detail"] == "Diagnosis is available only for failed runs"


def test_run_sync_and_diagnosis_enforce_tenant_isolation(
    client: TestClient, ds_client: FakeDolphinScheduler
) -> None:
    _, workflow_id, _ = create_published_workflow(client)
    run_id = client.post(f"/api/v1/workflows/{workflow_id}/runs", headers=auth_headers()).json()[
        "id"
    ]
    ds_client.snapshots["1"] = DSRunSnapshot(
        external_run_id="1",
        external_workflow_code=1001,
        status="failed",
        started_at=None,
        finished_at=None,
        error_summary="failed",
    )

    sync_response = client.post(
        f"/api/v1/runs/{run_id}/sync", headers=auth_headers("tenant-b-admin")
    )
    diagnosis_response = client.get(
        f"/api/v1/runs/{run_id}/diagnosis", headers=auth_headers("tenant-b-admin")
    )

    assert sync_response.status_code == 403
    assert diagnosis_response.status_code == 403


class UnavailableStartDS(FakeDolphinScheduler):
    def start_workflow(self, workflow_code: int) -> str:
        raise DolphinSchedulerUnavailableError("DolphinScheduler is unavailable")


def test_unavailable_ds_returns_error_and_never_fake_success(client: TestClient) -> None:
    _, workflow_id, _ = create_published_workflow(client)
    client.app.dependency_overrides[get_dolphinscheduler_client] = lambda: UnavailableStartDS()

    response = client.post(f"/api/v1/workflows/{workflow_id}/runs", headers=auth_headers())

    assert response.status_code == 503
    assert response.json()["detail"] == "DolphinScheduler is unavailable"
    runs = client.get(
        "/api/v1/runs",
        headers=auth_headers(),
        params={"workspace_id": 1},
    ).json()
    assert runs[0]["status"] == "failed"
    assert runs[0]["external_run_id"] is None
    assert runs[0]["error_summary"] == "DolphinScheduler could not start the run"
