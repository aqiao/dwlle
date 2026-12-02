import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.api.v1.data_assets import get_dataset_service
from app.models.identity import Role
from app.models.query import QueryColumn, TrinoResult
from app.services.dataset import DatasetService
from app.services.trino import TrinoReadOnlyClient
from tests.conftest import auth_headers
from tests.test_data_assets import (
    binding_payload,
    create_asset,
    create_workspace,
    grant_workspace_role,
)


class FakeDatasetTrino:
    def __init__(self) -> None:
        self.results = [
            TrinoResult(
                query_id="schema-1",
                columns=[
                    QueryColumn(name="column_name", type="varchar"),
                    QueryColumn(name="data_type", type="varchar"),
                    QueryColumn(name="is_nullable", type="varchar"),
                ],
                rows=[["id", "integer", "NO"], ["note", "varchar", "YES"]],
            ),
            TrinoResult(
                query_id="preview-1",
                columns=[
                    QueryColumn(name="id", type="integer"),
                    QueryColumn(name="note", type="varchar"),
                ],
                rows=[[1, None], [2, "ok"]],
            ),
        ]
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
        return self.results.pop(0)


@pytest.fixture()
def fake_dataset_trino(client: TestClient, db_session: Session) -> FakeDatasetTrino:
    fake = FakeDatasetTrino()
    client.app.dependency_overrides[get_dataset_service] = lambda: DatasetService(
        db_session, fake, timeout_seconds=2
    )
    return fake


def create_bound_dataset(client: TestClient) -> tuple[int, int]:
    workspace_id = create_workspace(client)
    asset_id = create_asset(client, workspace_id)["id"]
    response = client.put(
        f"/api/v1/dataassets/{asset_id}/bindings/development",
        headers=auth_headers(),
        json=binding_payload("development"),
    )
    assert response.status_code == 200
    return workspace_id, asset_id


def test_dataset_schema_uses_environment_binding_and_real_nullability(
    client: TestClient, fake_dataset_trino: FakeDatasetTrino
) -> None:
    workspace_id, asset_id = create_bound_dataset(client)

    response = client.get(
        f"/api/v1/dataassets/{asset_id}/schema",
        headers=auth_headers(),
        params={"environment": "development"},
    )

    assert response.status_code == 200
    assert response.json() == {
        "columns": [
            {"name": "id", "type": "integer", "nullable": False},
            {"name": "note", "type": "varchar", "nullable": True},
        ]
    }
    call = fake_dataset_trino.calls[0]
    assert '"iceberg"."information_schema"."columns"' in call["sql"]
    assert "table_schema = 'curated'" in call["sql"]
    assert "table_name = 'orders'" in call["sql"]
    assert call["workspace_id"] == workspace_id
    assert call["environment"] == "development"


def test_dataset_preview_is_select_only_and_limit_is_applied(
    client: TestClient, fake_dataset_trino: FakeDatasetTrino
) -> None:
    _, asset_id = create_bound_dataset(client)

    response = client.get(
        f"/api/v1/dataassets/{asset_id}/preview",
        headers=auth_headers(),
        params={"environment": "development", "limit": 2},
    )

    assert response.status_code == 200
    assert response.json()["rows"] == [[1, None], [2, "ok"]]
    assert response.json()["row_count"] == 2
    assert response.json()["columns"][0]["nullable"] is False
    preview_call = fake_dataset_trino.calls[1]
    assert preview_call["sql"] == 'SELECT * FROM "iceberg"."curated"."orders" LIMIT 2'
    assert preview_call["max_rows"] == 2


@pytest.mark.parametrize("limit", [0, 1001])
def test_dataset_preview_rejects_invalid_limits(
    client: TestClient, fake_dataset_trino: FakeDatasetTrino, limit: int
) -> None:
    _, asset_id = create_bound_dataset(client)
    response = client.get(
        f"/api/v1/dataassets/{asset_id}/preview",
        headers=auth_headers(),
        params={"limit": limit},
    )
    assert response.status_code == 422
    assert fake_dataset_trino.calls == []


def test_dataset_schema_and_preview_enforce_workspace_rbac(
    client: TestClient, fake_dataset_trino: FakeDatasetTrino, db_session: Session
) -> None:
    workspace_id, asset_id = create_bound_dataset(client)
    grant_workspace_role(db_session, "tenant-a-viewer", workspace_id, Role.VIEWER)

    viewer = client.get(
        f"/api/v1/dataassets/{asset_id}/schema", headers=auth_headers("tenant-a-viewer")
    )
    cross_tenant = client.get(
        f"/api/v1/dataassets/{asset_id}/preview", headers=auth_headers("tenant-b-admin")
    )

    assert viewer.status_code == 200
    assert cross_tenant.status_code == 403
    assert len(fake_dataset_trino.calls) == 1


def test_dataset_rejects_unsafe_physical_identifiers_before_trino(
    client: TestClient, fake_dataset_trino: FakeDatasetTrino
) -> None:
    _, asset_id = create_bound_dataset(client)
    payload = binding_payload("development")
    payload["table_name"] = "orders; DROP TABLE orders"
    client.put(
        f"/api/v1/dataassets/{asset_id}/bindings/development",
        headers=auth_headers(),
        json=payload,
    )

    response = client.get(f"/api/v1/dataassets/{asset_id}/schema", headers=auth_headers())

    assert response.status_code == 422
    assert fake_dataset_trino.calls == []


def test_read_only_trino_wrapper_rejects_ctas() -> None:
    fake = FakeDatasetTrino()
    client = TrinoReadOnlyClient(fake)
    with pytest.raises(ValueError, match="read-only"):
        client.execute(
            "CREATE TABLE copied AS SELECT 1 AS id",
            max_rows=1,
            timeout_seconds=1,
            workspace_id=1,
            environment="development",
        )
    assert fake.calls == []
