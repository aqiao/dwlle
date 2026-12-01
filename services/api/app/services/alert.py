from datetime import UTC, datetime

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.observability import Alert
from app.models.quality import QualityResult
from app.models.run import Run
from app.models.workflow import Workflow
from app.models.workspace import Workspace
from app.schemas.observability import AlertType
from app.services.infrastructure_binding import InfrastructureBindingService
from app.services.kubernetes_metrics import KubernetesMetricsError, KubernetesMetricsProvider
from app.services.table_metrics import TableMetricsProvider


class AlertService:
    def __init__(self, db: Session) -> None:
        self.db = db

    def list_alerts(
        self,
        tenant_id: str,
        workspace_id: int,
        environment: str | None = None,
    ) -> list[Alert]:
        statement = select(Alert).where(
            Alert.tenant_id == tenant_id,
            Alert.workspace_id == workspace_id,
        )
        if environment is not None:
            statement = statement.where(Alert.environment == environment)
        return list(
            self.db.scalars(statement.order_by(Alert.created_at.desc(), Alert.id.desc())).all()
        )

    def evaluate(
        self,
        tenant_id: str,
        workspace_id: int,
        environment: str,
        metrics_provider: KubernetesMetricsProvider,
        table_metrics_provider: TableMetricsProvider | None = None,
    ) -> list[Alert]:
        workspace = self.db.get(Workspace, workspace_id)
        if workspace is None or workspace.tenant_id != tenant_id:
            raise HTTPException(status_code=404, detail="Workspace not found")
        binding = InfrastructureBindingService(self.db).get(
            tenant_id, workspace_id, environment
        )
        try:
            metrics = metrics_provider.get_environment_metrics(binding.namespace)
        except KubernetesMetricsError as error:
            raise HTTPException(
                status_code=error.http_status,
                detail=error.public_message,
            ) from error

        alerts: list[Alert] = []
        if metrics.cpu_percent > binding.cpu_threshold_percent:
            alerts.append(
                self._persist(
                    tenant_id=tenant_id,
                    workspace_id=workspace_id,
                    environment=environment,
                    alert_type="cpu",
                    dedup_key=f"{environment}:cpu",
                    observed_value=metrics.cpu_percent,
                    threshold_value=binding.cpu_threshold_percent,
                    message=(
                        f"CPU utilization {metrics.cpu_percent:.2f}% exceeds "
                        f"{binding.cpu_threshold_percent:.2f}% in {binding.namespace}"
                    ),
                )
            )
        if metrics.memory_percent > binding.memory_threshold_percent:
            alerts.append(
                self._persist(
                    tenant_id=tenant_id,
                    workspace_id=workspace_id,
                    environment=environment,
                    alert_type="memory",
                    dedup_key=f"{environment}:memory",
                    observed_value=metrics.memory_percent,
                    threshold_value=binding.memory_threshold_percent,
                    message=(
                        f"Memory utilization {metrics.memory_percent:.2f}% exceeds "
                        f"{binding.memory_threshold_percent:.2f}% in {binding.namespace}"
                    ),
                )
            )

        runs = list(
            self.db.scalars(
                select(Run)
                .join(Workflow, Workflow.id == Run.workflow_id)
                .where(
                    Run.tenant_id == tenant_id,
                    Run.workspace_id == workspace_id,
                    Workflow.environment == environment,
                )
                .order_by(Run.id)
            ).all()
        )
        now = datetime.now(UTC)
        for run in runs:
            if run.status == "failed":
                alerts.append(
                    self._persist(
                        tenant_id=tenant_id,
                        workspace_id=workspace_id,
                        environment=environment,
                        alert_type="run_failed",
                        dedup_key=f"run:{run.id}:failed",
                        observed_value=1.0,
                        threshold_value=1.0,
                        message=f"Run {run.id} failed",
                        run_id=run.id,
                    )
                )
            if run.started_at is not None:
                finished_at = run.finished_at or now
                duration_seconds = max(
                    0.0,
                    (self._utc(finished_at) - self._utc(run.started_at)).total_seconds(),
                )
                if duration_seconds > binding.run_duration_threshold_seconds:
                    alerts.append(
                        self._persist(
                            tenant_id=tenant_id,
                            workspace_id=workspace_id,
                            environment=environment,
                            alert_type="run_duration",
                            dedup_key=f"run:{run.id}:duration",
                            observed_value=duration_seconds,
                            threshold_value=float(binding.run_duration_threshold_seconds),
                            message=(
                                f"Run {run.id} duration {duration_seconds:.0f}s exceeds "
                                f"{binding.run_duration_threshold_seconds}s"
                            ),
                            run_id=run.id,
                        )
                    )

        quality_results = list(
            self.db.scalars(
                select(QualityResult)
                .join(Run, Run.id == QualityResult.run_id)
                .join(Workflow, Workflow.id == Run.workflow_id)
                .where(
                    Run.tenant_id == tenant_id,
                    Run.workspace_id == workspace_id,
                    Workflow.environment == environment,
                    QualityResult.rule == "row_count",
                )
                .order_by(QualityResult.id)
            ).all()
        )
        for result in quality_results:
            row_count = self._observed_row_count(result.observed_value)
            if row_count is None and table_metrics_provider is not None:
                try:
                    row_count = table_metrics_provider.row_count(
                        result.dataset_asset_id, environment
                    )
                except HTTPException as error:
                    if error.status_code in {404, 422}:
                        continue
                    raise
            if row_count is None or row_count >= binding.row_count_threshold:
                continue
            alerts.append(
                self._persist(
                    tenant_id=tenant_id,
                    workspace_id=workspace_id,
                    environment=environment,
                    alert_type="row_count",
                    dedup_key=f"quality:{result.id}:row_count",
                    observed_value=float(row_count),
                    threshold_value=float(binding.row_count_threshold),
                    message=(
                        f"Dataset {result.dataset_asset_id} row count {row_count} is below "
                        f"{binding.row_count_threshold}"
                    ),
                    run_id=result.run_id,
                    quality_result_id=result.id,
                    dataset_asset_id=result.dataset_asset_id,
                )
            )

        self.db.commit()
        for alert in alerts:
            self.db.refresh(alert)
        return alerts

    def _persist(
        self,
        *,
        tenant_id: str,
        workspace_id: int,
        environment: str,
        alert_type: AlertType,
        dedup_key: str,
        observed_value: float,
        threshold_value: float,
        message: str,
        run_id: int | None = None,
        quality_result_id: int | None = None,
        dataset_asset_id: int | None = None,
    ) -> Alert:
        alert = self.db.scalar(
            select(Alert).where(
                Alert.tenant_id == tenant_id,
                Alert.workspace_id == workspace_id,
                Alert.dedup_key == dedup_key,
            )
        )
        if alert is None:
            alert = Alert(
                tenant_id=tenant_id,
                workspace_id=workspace_id,
                environment=environment,
                alert_type=alert_type,
                dedup_key=dedup_key,
                observed_value=observed_value,
                threshold_value=threshold_value,
                message=message,
                run_id=run_id,
                quality_result_id=quality_result_id,
                dataset_asset_id=dataset_asset_id,
            )
            self.db.add(alert)
        else:
            alert.observed_value = observed_value
            alert.threshold_value = threshold_value
            alert.message = message
        self.db.flush()
        return alert

    @staticmethod
    def _observed_row_count(observed_value: str | None) -> int | None:
        if observed_value is None:
            return None
        value = observed_value.strip()
        if not value.isdecimal():
            return None
        return int(value)

    @staticmethod
    def _utc(value: datetime) -> datetime:
        if value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value.astimezone(UTC)
