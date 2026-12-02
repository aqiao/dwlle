from datetime import UTC, datetime

from sqlalchemy import DateTime, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


class QualityResult(Base):
    __tablename__ = "quality_results"
    __table_args__ = (
        UniqueConstraint("run_id", "node_id", "rule", name="uq_quality_result_run_node_rule"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("runs.id"), index=True)
    node_id: Mapped[str] = mapped_column(String(80))
    rule: Mapped[str] = mapped_column(String(20))
    dataset_asset_id: Mapped[int] = mapped_column(ForeignKey("data_assets.id"), index=True)
    status: Mapped[str] = mapped_column(String(20), index=True)
    violation_count: Mapped[int | None] = mapped_column(nullable=True)
    observed_value: Mapped[str | None] = mapped_column(String(255), nullable=True)
    error_summary: Mapped[str] = mapped_column(String(1000), default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC)
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        onupdate=lambda: datetime.now(UTC),
    )
