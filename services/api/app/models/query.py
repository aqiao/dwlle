from dataclasses import dataclass
from datetime import datetime
from typing import Literal


@dataclass(frozen=True, slots=True)
class QueryColumn:
    name: str
    type: str


@dataclass(frozen=True, slots=True)
class TrinoResult:
    query_id: str
    columns: list[QueryColumn]
    rows: list[list[object]]
    scan_bytes: int | None = None


@dataclass(frozen=True, slots=True)
class QueryRecord:
    query_id: str
    tenant_id: str
    workspace_id: int
    environment: str
    sql: str
    max_rows: int
    status: Literal["succeeded", "failed"]
    columns: list[QueryColumn]
    rows: list[list[object]]
    error_summary: str
    elapsed_ms: int
    created_at: datetime

    @property
    def row_count(self) -> int:
        return len(self.rows)
