import pytest
from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.models.data_asset import DataAsset, DataAssetBinding
from app.models.query import QueryColumn, TrinoResult
from app.models.workspace import Workspace
from app.services.table_metrics import TrinoTableMetricsProvider


class FakeTrinoClient:
    def __init__(self, value: object) -> None:
        self.value = value
        self.sql = ""

    def execute(
        self,
        sql: str,
        *,
        max_rows: int,
        timeout_seconds: float,
        workspace_id: int,
        environment: str,
    ) -> TrinoResult:
        self.sql = sql
        return TrinoResult(
            query_id="test-query",
            columns=[QueryColumn(name="row_count", type="bigint")],
            rows=[[self.value]],
        )


def create_dataset(db: Session) -> DataAsset:
    workspace = Workspace(tenant_id="tenant-a", workspace_key="metrics", name="Metrics")
    db.add(workspace)
    db.flush()
    asset = DataAsset(
        tenant_id=workspace.tenant_id,
        workspace_id=workspace.id,
        asset_key="events",
        name="Events",
        asset_type="dataset",
    )
    db.add(asset)
    db.flush()
    db.add(
        DataAssetBinding(
            asset_id=asset.id,
            environment="development",
            catalog="polaris",
            database_name="demo",
            table_name="events",
        )
    )
    db.commit()
    return asset


def test_row_count_uses_environment_table_binding(db_session: Session) -> None:
    asset = create_dataset(db_session)
    client = FakeTrinoClient(7)
    provider = TrinoTableMetricsProvider(db_session, client)

    assert provider.row_count(asset.id, "development") == 7
    assert client.sql == 'SELECT COUNT(*) AS row_count FROM "polaris"."demo"."events"'


def test_row_count_rejects_invalid_result(db_session: Session) -> None:
    asset = create_dataset(db_session)
    provider = TrinoTableMetricsProvider(db_session, FakeTrinoClient("not-a-number"))

    with pytest.raises(HTTPException, match="invalid row-count result"):
        provider.row_count(asset.id, "development")
