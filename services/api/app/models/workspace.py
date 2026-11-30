from datetime import UTC, datetime

from sqlalchemy import BigInteger, DateTime, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base

DEFAULT_MAX_CONCURRENT_RUNS = 5
DEFAULT_QUERY_TIMEOUT_SECONDS = 30
DEFAULT_MAX_RESULT_ROWS = 1000
DEFAULT_MAX_SCAN_BYTES = 10 * 1024**3


class Workspace(Base):
    __tablename__ = "workspaces"
    __table_args__ = (
        UniqueConstraint("tenant_id", "workspace_key", name="uq_workspace_tenant_key"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(80), index=True)
    workspace_key: Mapped[str] = mapped_column(String(50), index=True)
    name: Mapped[str] = mapped_column(String(80))
    description: Mapped[str] = mapped_column(String(500), default="")
    environment: Mapped[str] = mapped_column(String(20), default="development")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        onupdate=lambda: datetime.now(UTC),
    )


class WorkspaceQuota(Base):
    __tablename__ = "workspace_quotas"

    workspace_id: Mapped[int] = mapped_column(
        ForeignKey("workspaces.id"), primary_key=True
    )
    max_concurrent_runs: Mapped[int] = mapped_column(default=DEFAULT_MAX_CONCURRENT_RUNS)
    query_timeout_seconds: Mapped[int] = mapped_column(default=DEFAULT_QUERY_TIMEOUT_SECONDS)
    max_result_rows: Mapped[int] = mapped_column(default=DEFAULT_MAX_RESULT_ROWS)
    max_scan_bytes: Mapped[int] = mapped_column(BigInteger, default=DEFAULT_MAX_SCAN_BYTES)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        onupdate=lambda: datetime.now(UTC),
    )
