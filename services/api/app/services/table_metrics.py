from typing import Protocol

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from app.services.data_asset import DataAssetService
from app.services.dataset import DatasetService
from app.services.trino import TrinoClientProtocol, TrinoError


class TableMetricsProvider(Protocol):
    def row_count(self, asset_id: int, environment: str) -> int: ...


class TrinoTableMetricsProvider:
    def __init__(
        self,
        db: Session,
        client: TrinoClientProtocol,
        timeout_seconds: float = 30,
    ) -> None:
        self.db = db
        self.client = client
        self.timeout_seconds = timeout_seconds

    def row_count(self, asset_id: int, environment: str) -> int:
        asset = DataAssetService(self.db).get(asset_id)
        if asset.asset_type != "dataset":
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Row-count metrics require a DatasetAsset",
            )
        table = DatasetService(self.db, self.client, self.timeout_seconds)._binding(
            asset_id, environment
        )
        quoted_table = ".".join(f'"{part}"' for part in table)
        try:
            result = self.client.execute(
                f"SELECT COUNT(*) AS row_count FROM {quoted_table}",
                max_rows=1,
                timeout_seconds=self.timeout_seconds,
                workspace_id=asset.workspace_id,
                environment=environment,
            )
        except TrinoError as error:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY, detail=str(error)
            ) from error
        if len(result.rows) != 1 or len(result.rows[0]) != 1:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Trino returned an invalid row-count result",
            )
        value = result.rows[0][0]
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Trino returned an invalid row-count result",
            )
        return value
