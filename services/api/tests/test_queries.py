import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.api.v1.queries import get_query_service
from app.models.identity import Role
from app.models.query import QueryColumn, TrinoResult
from app.services.query import QueryService
from app.services.trino import TrinoError, TrinoTimeoutError, TrinoUnavailableError
from tests.conftest import auth_headers
from tests.test_auth import grant_workspace_role
from tests.test_scenarios_workflows import create_workspace


class FakeTrinoClient:
    def __init__(self) -> None:
        self.result = TrinoResult(
            query_id="trino-1",
            columns=[QueryColumn(name="id", type="integer")],
            rows=[[1]],
        )
        self.error: TrinoError | None = None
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
                "sql": sql,
                "max_rows": max_rows,
                "timeout_seconds": timeout_seconds,
                "workspace_id": workspace_id,
                "environment": environment,
            }
        )
        if self.error is not None:
            raise self.error
        return self.result


@pytest.fixture()
def fake_trino(client: TestClient) -> FakeTrinoClient:
    fake = FakeTrinoClient()
    service = QueryService(fake, timeout_seconds=2)
    client.app.dependency_overrides[get_query_service] = lambda: service
    return fake


def query_payload(workspace_id: int) -> dict[str, object]:
    return {
        "workspace_id": workspace_id,
        "environment": "development",
        "sql": "SELECT 1 AS id",
        "max_rows": 100,
    }


def test_execute_query_and_list_history(
    client: TestClient, fake_trino: FakeTrinoClient
) -> None:
    workspace_id = create_workspace(client)
    payload = query_payload(workspace_id)
    del payload["max_rows"]

    response = client.post("/api/v1/queries", headers=auth_headers(), json=payload)

    assert response.status_code == 200
    body = response.json()
    assert set(body) == {
        "query_id",
        "status",
        "columns",
        "rows",
        "row_count",
        "error_summary",
        "elapsed_ms",
    }
    assert body["query_id"] == "trino-1"
    assert body["status"] == "succeeded"
    assert body["columns"] == [{"name": "id", "type": "integer"}]
    assert body["rows"] == [[1]]
    assert body["row_count"] == 1
    assert body["error_summary"] == ""
    assert body["elapsed_ms"] >= 0
    assert fake_trino.calls[0]["max_rows"] == 100
    assert fake_trino.calls[0]["timeout_seconds"] == 2

    history = client.get(
        "/api/v1/queries", headers=auth_headers(), params={"workspace_id": workspace_id}
    )
    assert history.status_code == 200
    assert history.json() == [body]


def test_actual_result_is_truncated_to_requested_limit(
    client: TestClient, fake_trino: FakeTrinoClient
) -> None:
    workspace_id = create_workspace(client)
    fake_trino.result.rows[:] = [[1], [2], [3], [4]]
    payload = query_payload(workspace_id)
    payload["max_rows"] = 2

    response = client.post("/api/v1/queries", headers=auth_headers(), json=payload)

    assert response.status_code == 200
    assert response.json()["rows"] == [[1], [2]]
    assert response.json()["row_count"] == 2


@pytest.mark.parametrize("max_rows", [0, 1001])
def test_rejects_result_limit_outside_contract(
    client: TestClient, fake_trino: FakeTrinoClient, max_rows: int
) -> None:
    workspace_id = create_workspace(client)
    payload = query_payload(workspace_id)
    payload["max_rows"] = max_rows

    response = client.post("/api/v1/queries", headers=auth_headers(), json=payload)

    assert response.status_code == 422
    assert fake_trino.calls == []


@pytest.mark.parametrize(
    "sql",
    [
        "DELETE FROM orders",
        "CREATE TABLE copied AS SELECT * FROM orders",
        "SELECT 1; SELECT 2",
        "WITH ids AS (SELECT 1) INSERT INTO orders SELECT * FROM ids",
    ],
)
def test_rejects_non_interactive_sql_before_calling_trino(
    client: TestClient, fake_trino: FakeTrinoClient, sql: str
) -> None:
    workspace_id = create_workspace(client)
    payload = query_payload(workspace_id)
    payload["sql"] = sql

    response = client.post("/api/v1/queries", headers=auth_headers(), json=payload)

    assert response.status_code == 422
    assert fake_trino.calls == []


@pytest.mark.parametrize(
    ("error", "summary"),
    [
        (TrinoUnavailableError("Trino is unavailable"), "Trino is unavailable"),
        (
            TrinoTimeoutError("Trino query exceeded its execution timeout"),
            "Trino query exceeded its execution timeout",
        ),
    ],
)
def test_engine_failures_are_explicit_and_recorded(
    client: TestClient,
    fake_trino: FakeTrinoClient,
    error: TrinoError,
    summary: str,
) -> None:
    workspace_id = create_workspace(client)
    fake_trino.error = error

    response = client.post(
        "/api/v1/queries", headers=auth_headers(), json=query_payload(workspace_id)
    )

    assert response.status_code == 200
    assert response.json()["status"] == "failed"
    assert response.json()["error_summary"] == summary
    assert response.json()["rows"] == []
    history = client.get(
        "/api/v1/queries", headers=auth_headers(), params={"workspace_id": workspace_id}
    )
    assert history.json()[0]["error_summary"] == summary


def test_unconfigured_real_client_never_fabricates_results(client: TestClient) -> None:
    workspace_id = create_workspace(client)

    response = client.post(
        "/api/v1/queries", headers=auth_headers(), json=query_payload(workspace_id)
    )

    assert response.status_code == 200
    assert response.json()["status"] == "failed"
    assert response.json()["error_summary"] == "Trino is not configured"
    assert response.json()["rows"] == []


def test_query_permissions_and_history_isolation(
    client: TestClient, fake_trino: FakeTrinoClient, db_session: Session
) -> None:
    workspace_id = create_workspace(client)
    grant_workspace_role(db_session, "tenant-a-viewer", workspace_id, Role.VIEWER)

    viewer_execute = client.post(
        "/api/v1/queries",
        headers=auth_headers("tenant-a-viewer"),
        json=query_payload(workspace_id),
    )
    viewer_history = client.get(
        "/api/v1/queries",
        headers=auth_headers("tenant-a-viewer"),
        params={"workspace_id": workspace_id},
    )
    other_tenant_execute = client.post(
        "/api/v1/queries",
        headers=auth_headers("tenant-b-admin"),
        json=query_payload(workspace_id),
    )
    other_tenant_history = client.get(
        "/api/v1/queries",
        headers=auth_headers("tenant-b-admin"),
        params={"workspace_id": workspace_id},
    )

    assert viewer_execute.status_code == 403
    assert viewer_history.status_code == 200
    assert viewer_history.json() == []
    assert other_tenant_execute.status_code == 403
    assert other_tenant_history.status_code == 403
    assert fake_trino.calls == []
