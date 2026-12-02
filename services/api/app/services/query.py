from datetime import UTC, datetime
from threading import Lock
from time import monotonic
from uuid import uuid4

from app.models.query import QueryRecord
from app.schemas.query import QueryCreate
from app.services.trino import TrinoClientProtocol, TrinoError, TrinoScanLimitError


class QueryService:
    def __init__(self, client: TrinoClientProtocol, timeout_seconds: float = 30) -> None:
        self.client = client
        self.timeout_seconds = timeout_seconds
        self._history: list[QueryRecord] = []
        self._history_lock = Lock()

    def execute(
        self,
        tenant_id: str,
        payload: QueryCreate,
        *,
        query_timeout_seconds: int | None = None,
        max_result_rows: int | None = None,
        max_scan_bytes: int | None = None,
    ) -> QueryRecord:
        started = monotonic()
        created_at = datetime.now(UTC)
        local_query_id = f"local-{uuid4()}"
        timeout_seconds = self.timeout_seconds
        if query_timeout_seconds is not None:
            timeout_seconds = min(timeout_seconds, query_timeout_seconds)
        max_rows = payload.max_rows
        if max_result_rows is not None:
            max_rows = min(max_rows, max_result_rows)
        try:
            result = self.client.execute(
                payload.sql,
                max_rows=max_rows,
                timeout_seconds=timeout_seconds,
                workspace_id=payload.workspace_id,
                environment=payload.environment,
            )
            if (
                max_scan_bytes is not None
                and result.scan_bytes is not None
                and result.scan_bytes > max_scan_bytes
            ):
                raise TrinoScanLimitError(
                    "Workspace scan byte quota exceeded after query execution"
                )
            record = QueryRecord(
                query_id=result.query_id,
                tenant_id=tenant_id,
                workspace_id=payload.workspace_id,
                environment=payload.environment,
                sql=payload.sql,
                max_rows=max_rows,
                status="succeeded",
                columns=result.columns,
                rows=result.rows[:max_rows],
                error_summary="",
                elapsed_ms=self._elapsed_ms(started),
                created_at=created_at,
            )
        except TrinoError as error:
            record = QueryRecord(
                query_id=local_query_id,
                tenant_id=tenant_id,
                workspace_id=payload.workspace_id,
                environment=payload.environment,
                sql=payload.sql,
                max_rows=max_rows,
                status="failed",
                columns=[],
                rows=[],
                error_summary=str(error)[:500],
                elapsed_ms=self._elapsed_ms(started),
                created_at=created_at,
            )
        with self._history_lock:
            self._history.append(record)
        return record

    def list_history(self, tenant_id: str, workspace_id: int) -> list[QueryRecord]:
        with self._history_lock:
            return [
                record
                for record in reversed(self._history)
                if record.tenant_id == tenant_id and record.workspace_id == workspace_id
            ]

    @staticmethod
    def _elapsed_ms(started: float) -> int:
        return max(0, int((monotonic() - started) * 1000))
