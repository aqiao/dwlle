from typing import Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.quality import QualityResult
from app.models.run import Run
from app.models.workflow import WorkflowVersion
from app.schemas.workflow import WorkflowDefinition
from app.services.redaction import redact_evidence

QualityRuleName = Literal["not_null", "unique", "row_count", "freshness"]


class QualityResultService:
    def __init__(self, db: Session) -> None:
        self.db = db

    def record(
        self,
        *,
        run_id: int,
        node_id: str,
        rule: QualityRuleName,
        status: Literal["passed", "failed"],
        violation_count: int | None = None,
        observed_value: str | None = None,
        error_summary: str = "",
    ) -> QualityResult:
        run = self.db.get(Run, run_id)
        version = self.db.get(WorkflowVersion, run.workflow_version_id) if run else None
        if run is None or version is None:
            raise ValueError("Run or published workflow version not found")
        definition = WorkflowDefinition.model_validate(version.definition)
        node = next(
            (
                item
                for item in definition.nodes
                if item.id == node_id and item.type == "quality_check"
            ),
            None,
        )
        if node is None or node.config.get("rule") != rule:
            raise ValueError("Quality result does not match a node in the run's published version")
        if violation_count is not None and violation_count < 0:
            raise ValueError("violation_count must not be negative")
        dataset_asset_id = node.config["dataset_asset_id"]
        if not isinstance(dataset_asset_id, int):
            raise ValueError("Quality node has an invalid dataset asset")
        result = self.db.scalar(
            select(QualityResult).where(
                QualityResult.run_id == run.id,
                QualityResult.node_id == node_id,
                QualityResult.rule == rule,
            )
        )
        if result is None:
            result = QualityResult(
                run_id=run.id,
                node_id=node_id,
                rule=rule,
                dataset_asset_id=dataset_asset_id,
                status=status,
            )
            self.db.add(result)
        result.status = status
        result.violation_count = violation_count
        result.observed_value = observed_value[:255] if observed_value is not None else None
        result.error_summary = redact_evidence(error_summary)[:1000]
        self.db.commit()
        self.db.refresh(result)
        return result

    def list_for_run(self, tenant_id: str, run_id: int) -> list[QualityResult]:
        run = self.db.get(Run, run_id)
        if run is None or run.tenant_id != tenant_id:
            return []
        return list(
            self.db.scalars(
                select(QualityResult)
                .where(QualityResult.run_id == run.id)
                .order_by(QualityResult.id)
            ).all()
        )
