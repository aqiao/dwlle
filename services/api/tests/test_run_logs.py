from datetime import UTC, datetime

from fastapi.testclient import TestClient

from app.clients.dolphinscheduler import (
    DolphinSchedulerUnavailableError,
    DSTaskLog,
    get_dolphinscheduler_client,
)
from tests.conftest import FakeDolphinScheduler, auth_headers
from tests.test_runs import create_published_workflow


def create_run(client: TestClient) -> tuple[int, int]:
    workspace_id, workflow_id, _ = create_published_workflow(client)
    response = client.post(f"/api/v1/workflows/{workflow_id}/runs", headers=auth_headers())
    return workspace_id, response.json()["id"]


def test_viewer_reads_bounded_redacted_logs(
    client: TestClient, ds_client: FakeDolphinScheduler
) -> None:
    workspace_id, run_id = create_run(client)
    assigned = client.put(
        f"/api/v1/workspaces/{workspace_id}/members",
        headers=auth_headers(),
        json={"subject": "tenant-a-viewer", "role": "Viewer"},
    )
    assert assigned.status_code == 200
    ds_client.logs["1"] = [
        DSTaskLog(
            task_instance_id=501,
            task_name="sql-1",
            state="FAILURE",
            started_at=datetime(2026, 11, 30, 10, 0, tzinfo=UTC),
            finished_at=datetime(2026, 11, 30, 10, 1, tzinfo=UTC),
            message=(
                'Trino failed {"password":"do-not-return"} '
                "Authorization: Bearer do-not-return-either\n" + "x" * 5000
            ),
        ),
        DSTaskLog(
            task_instance_id=502,
            task_name="quality-1",
            state="SUCCESS",
            started_at=None,
            finished_at=None,
            message="ok",
        ),
    ]

    response = client.get(
        f"/api/v1/runs/{run_id}/logs",
        headers=auth_headers("tenant-a-viewer"),
        params={"limit": 1},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["run_id"] == run_id
    assert len(body["entries"]) == 1
    entry = body["entries"][0]
    assert entry["task_instance_id"] == 501
    assert len(entry["message"]) == 4000
    assert "do-not-return" not in response.text
    assert '"password":"[REDACTED]"' in entry["message"]
    assert "ds_base_url" not in body
    assert "token" not in body


def test_logs_enforce_tenant_isolation_and_limit(client: TestClient) -> None:
    _, run_id = create_run(client)

    other_tenant = client.get(
        f"/api/v1/runs/{run_id}/logs", headers=auth_headers("tenant-b-admin")
    )
    excessive_limit = client.get(
        f"/api/v1/runs/{run_id}/logs", headers=auth_headers(), params={"limit": 101}
    )

    assert other_tenant.status_code == 403
    assert excessive_limit.status_code == 422


def test_logs_require_external_instance(client: TestClient) -> None:
    workspace_id, workflow_id, _ = create_published_workflow(client)

    class NoStartDS(FakeDolphinScheduler):
        def start_workflow(self, workflow_code: int) -> str:
            raise DolphinSchedulerUnavailableError("DolphinScheduler is unavailable")

    client.app.dependency_overrides[get_dolphinscheduler_client] = lambda: NoStartDS()
    failed = client.post(f"/api/v1/workflows/{workflow_id}/runs", headers=auth_headers())
    runs = client.get(
        "/api/v1/runs", headers=auth_headers(), params={"workspace_id": workspace_id}
    ).json()
    response = client.get(f"/api/v1/runs/{runs[0]['id']}/logs", headers=auth_headers())

    assert failed.status_code == 503
    assert response.status_code == 409
    assert response.json()["detail"] == "Run has no DolphinScheduler instance ID"
