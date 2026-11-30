from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.workspace import (
    DEFAULT_MAX_CONCURRENT_RUNS,
    DEFAULT_MAX_RESULT_ROWS,
    DEFAULT_MAX_SCAN_BYTES,
    DEFAULT_QUERY_TIMEOUT_SECONDS,
    WorkspaceQuota,
)
from app.schemas.workspace import WorkspaceQuotaUpdate


class WorkspaceQuotaService:
    def __init__(self, db: Session) -> None:
        self.db = db

    def get(self, workspace_id: int, *, for_update: bool = False) -> WorkspaceQuota:
        statement = select(WorkspaceQuota).where(WorkspaceQuota.workspace_id == workspace_id)
        if for_update:
            statement = statement.with_for_update()
        quota = self.db.scalar(statement)
        if quota is None:
            quota = WorkspaceQuota(
                workspace_id=workspace_id,
                max_concurrent_runs=DEFAULT_MAX_CONCURRENT_RUNS,
                query_timeout_seconds=DEFAULT_QUERY_TIMEOUT_SECONDS,
                max_result_rows=DEFAULT_MAX_RESULT_ROWS,
                max_scan_bytes=DEFAULT_MAX_SCAN_BYTES,
            )
            self.db.add(quota)
            self.db.commit()
            self.db.refresh(quota)
        return quota

    def update(self, workspace_id: int, payload: WorkspaceQuotaUpdate) -> WorkspaceQuota:
        quota = self.get(workspace_id, for_update=True)
        quota.max_concurrent_runs = payload.max_concurrent_runs
        quota.query_timeout_seconds = payload.query_timeout_seconds
        quota.max_result_rows = payload.max_result_rows
        quota.max_scan_bytes = payload.max_scan_bytes
        self.db.commit()
        self.db.refresh(quota)
        return quota
