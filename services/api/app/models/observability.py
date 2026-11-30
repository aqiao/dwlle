from datetime import UTC, datetime

from sqlalchemy import DateTime, Float, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


class InfrastructureBinding(Base):
    __tablename__ = "infrastructure_bindings"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id", "environment", name="uq_infrastructure_binding_environment"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    workspace_id: Mapped[int] = mapped_column(ForeignKey("workspaces.id"), index=True)
    environment: Mapped[str] = mapped_column(String(20))
    namespace: Mapped[str] = mapped_column(String(63))
    cpu_threshold_percent: Mapped[float] = mapped_column(Float, default=80.0)
    memory_threshold_percent: Mapped[float] = mapped_column(Float, default=80.0)
    run_duration_threshold_seconds: Mapped[int] = mapped_column(default=3600)
    row_count_threshold: Mapped[int] = mapped_column(default=1)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC)
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        onupdate=lambda: datetime.now(UTC),
    )


class Alert(Base):
    __tablename__ = "alerts"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "workspace_id", "dedup_key", name="uq_alert_workspace_dedup_key"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(80), index=True)
    workspace_id: Mapped[int] = mapped_column(ForeignKey("workspaces.id"), index=True)
    environment: Mapped[str] = mapped_column(String(20), index=True)
    alert_type: Mapped[str] = mapped_column(String(30), index=True)
    dedup_key: Mapped[str] = mapped_column(String(160))
    message: Mapped[str] = mapped_column(String(500))
    observed_value: Mapped[float] = mapped_column(Float)
    threshold_value: Mapped[float] = mapped_column(Float)
    run_id: Mapped[int | None] = mapped_column(ForeignKey("runs.id"), nullable=True, index=True)
    quality_result_id: Mapped[int | None] = mapped_column(
        ForeignKey("quality_results.id"), nullable=True
    )
    dataset_asset_id: Mapped[int | None] = mapped_column(
        ForeignKey("data_assets.id"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC), index=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        onupdate=lambda: datetime.now(UTC),
    )
