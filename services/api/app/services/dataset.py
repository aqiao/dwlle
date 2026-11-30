import re
from typing import cast

from fastapi import HTTPException, status
from pydantic import JsonValue
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.data_asset import DataAssetBinding
from app.models.query import TrinoResult
from app.schemas.data_asset import DatasetColumnRead, DatasetPreviewRead, DatasetSchemaRead
from app.services.data_asset import DataAssetService
from app.services.trino import TrinoClientProtocol, TrinoError

_IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


class DatasetService:
    def __init__(
        self, db: Session, client: TrinoClientProtocol, timeout_seconds: float = 30
    ) -> None:
        self.db = db
        self.client = client
        self.timeout_seconds = timeout_seconds

    def schema(self, asset_id: int, environment: str) -> DatasetSchemaRead:
        table = self._binding(asset_id, environment)
        sql = (
            "SELECT column_name, data_type, is_nullable "
            f'FROM "{table[0]}"."information_schema"."columns" '
            f"WHERE table_schema = '{self._literal(table[1])}' "
            f"AND table_name = '{self._literal(table[2])}' ORDER BY ordinal_position"
        )
        result = self._execute(sql, asset_id, environment, max_rows=10_000)
        columns: list[DatasetColumnRead] = []
        for row in result.rows:
            if len(row) != 3 or not all(isinstance(value, str) for value in row):
                raise HTTPException(
                    status_code=status.HTTP_502_BAD_GATEWAY,
                    detail="Trino returned invalid Dataset schema metadata",
                )
            name, data_type, is_nullable = row
            if not isinstance(name, str) or not isinstance(data_type, str):
                raise HTTPException(
                    status_code=status.HTTP_502_BAD_GATEWAY,
                    detail="Trino returned invalid Dataset schema metadata",
                )
            columns.append(
                DatasetColumnRead(name=name, type=data_type, nullable=is_nullable == "YES")
            )
        return DatasetSchemaRead(columns=columns)

    def preview(self, asset_id: int, environment: str, limit: int) -> DatasetPreviewRead:
        schema = self.schema(asset_id, environment)
        table = self._binding(asset_id, environment)
        quoted_table = ".".join(f'"{part}"' for part in table)
        result = self._execute(
            f"SELECT * FROM {quoted_table} LIMIT {limit}",
            asset_id,
            environment,
            max_rows=limit,
        )
        return DatasetPreviewRead(
            columns=schema.columns,
            rows=cast(list[list[JsonValue]], result.rows[:limit]),
            row_count=len(result.rows[:limit]),
        )

    def _binding(self, asset_id: int, environment: str) -> tuple[str, str, str]:
        asset = DataAssetService(self.db).get(asset_id)
        if asset.asset_type != "dataset":
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Schema and preview require a DatasetAsset",
            )
        binding = self.db.scalar(
            select(DataAssetBinding).where(
                DataAssetBinding.asset_id == asset.id,
                DataAssetBinding.environment == environment,
            )
        )
        if binding is None or not all(
            (binding.catalog, binding.database_name, binding.table_name)
        ):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"DatasetAsset has no complete table binding for {environment}",
            )
        table = (binding.catalog, binding.database_name, binding.table_name)
        if any(not _IDENTIFIER.fullmatch(part) for part in table):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Dataset physical identifiers must be simple SQL identifiers",
            )
        return table

    def _execute(
        self, sql: str, asset_id: int, environment: str, *, max_rows: int
    ) -> TrinoResult:
        asset = DataAssetService(self.db).get(asset_id)
        try:
            return self.client.execute(
                sql,
                max_rows=max_rows,
                timeout_seconds=self.timeout_seconds,
                workspace_id=asset.workspace_id,
                environment=environment,
            )
        except TrinoError as error:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY, detail=str(error)
            ) from error

    @staticmethod
    def _literal(value: str) -> str:
        return value.replace("'", "''")
