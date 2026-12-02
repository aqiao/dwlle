from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.clients.dolphinscheduler import DolphinSchedulerError, DolphinSchedulerGateway
from app.models.run import Run
from app.models.workflow import Workflow, WorkflowVersion
from app.models.workspace import Workspace
from app.schemas.run import RunLogsRead, TaskLogEntry
from app.services.quality import QualityResultService
from app.services.quota import WorkspaceQuotaService
from app.services.redaction import redact_evidence, redact_log, redact_text


class RunService:
    def __init__(self, db: Session, ds_client: DolphinSchedulerGateway | None = None) -> None:
        self.db = db
        self.ds_client = ds_client

    def create(self, tenant_id: str, workflow_id: int) -> Run:
        workflow = self.db.get(Workflow, workflow_id)
        if workflow is None or workflow.tenant_id != tenant_id:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workflow not found")
        if workflow.current_version == 0:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Workflow must be published before creating a run",
            )
        version = self.db.scalar(
            select(WorkflowVersion).where(
                WorkflowVersion.workflow_id == workflow_id,
                WorkflowVersion.version == workflow.current_version,
            )
        )
        if version is None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Published workflow version not found",
            )

        if version.external_workflow_code is None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Published workflow version has no DolphinScheduler mapping",
            )
        quota = WorkspaceQuotaService(self.db).get(workflow.workspace_id, for_update=True)
        active_runs = self.db.scalar(
            select(func.count())
            .select_from(Run)
            .where(
                Run.workspace_id == workflow.workspace_id,
                Run.status.in_(("queued", "running")),
            )
        )
        if active_runs is not None and active_runs >= quota.max_concurrent_runs:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Workspace concurrent run quota exceeded",
            )

        run = Run(
            tenant_id=tenant_id,
            workspace_id=workflow.workspace_id,
            workflow_id=workflow.id,
            workflow_version_id=version.id,
            status="queued",
            trigger_type="manual",
        )
        return self._start(run, version.external_workflow_code)

    def retry(self, tenant_id: str, run_id: int) -> Run:
        original = self.get(tenant_id, run_id)
        version = self.db.get(WorkflowVersion, original.workflow_version_id)
        if (
            version is None
            or version.workflow_id != original.workflow_id
            or version.external_workflow_code is None
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Run has no DolphinScheduler workflow mapping",
            )
        run = Run(
            tenant_id=original.tenant_id,
            workspace_id=original.workspace_id,
            workflow_id=original.workflow_id,
            workflow_version_id=original.workflow_version_id,
            status="queued",
            trigger_type="retry",
            attempt=original.attempt + 1,
        )
        return self._start(run, version.external_workflow_code)

    def _start(self, run: Run, external_workflow_code: int) -> Run:
        if self.ds_client is None:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="DolphinScheduler execution is not configured",
            )
        self.db.add(run)
        self.db.commit()
        try:
            run.external_run_id = self.ds_client.start_workflow(external_workflow_code)
        except DolphinSchedulerError as error:
            run.status = "failed"
            run.error_summary = "DolphinScheduler could not start the run"
            self.db.commit()
            raise HTTPException(
                status_code=error.http_status, detail=error.public_message
            ) from error
        self.db.commit()
        self.db.refresh(run)
        return run

    def sync(self, tenant_id: str, run_id: int) -> Run:
        run = self.get(tenant_id, run_id)
        if run.external_run_id is None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Run has no DolphinScheduler instance ID",
            )
        if self.ds_client is None:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="DolphinScheduler execution is not configured",
            )
        version = self.db.get(WorkflowVersion, run.workflow_version_id)
        if version is None or version.external_workflow_code is None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Run has no DolphinScheduler workflow mapping",
            )
        try:
            snapshot = self.ds_client.get_workflow_run(run.external_run_id)
        except DolphinSchedulerError as error:
            raise HTTPException(
                status_code=error.http_status, detail=error.public_message
            ) from error
        if snapshot.external_workflow_code != version.external_workflow_code:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="DolphinScheduler instance does not match the published workflow version",
            )
        run.status = snapshot.status
        run.started_at = snapshot.started_at
        run.finished_at = snapshot.finished_at
        run.error_summary = redact_evidence(snapshot.error_summary)
        self.db.commit()
        result_service = QualityResultService(self.db)
        for quality_result in snapshot.quality_results:
            result_service.record(
                run_id=run.id,
                node_id=quality_result.node_id,
                rule=quality_result.rule,
                status=quality_result.status,
                violation_count=quality_result.violation_count,
                observed_value=quality_result.observed_value,
                error_summary=quality_result.error_summary,
            )
        self.db.refresh(run)
        return run

    def logs(self, tenant_id: str, run_id: int, limit: int = 100) -> RunLogsRead:
        run = self.get(tenant_id, run_id)
        if run.external_run_id is None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Run has no DolphinScheduler instance ID",
            )
        if self.ds_client is None:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="DolphinScheduler log retrieval is not configured",
            )
        if not 1 <= limit <= 100:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Log entry limit must be between 1 and 100",
            )
        try:
            entries = self.ds_client.get_task_logs(run.external_run_id, limit)
        except DolphinSchedulerError as error:
            raise HTTPException(
                status_code=error.http_status, detail=error.public_message
            ) from error
        return RunLogsRead(
            run_id=run.id,
            entries=[
                TaskLogEntry(
                    task_instance_id=entry.task_instance_id,
                    task_name=redact_text(entry.task_name, 120),
                    state=redact_text(entry.state, 40),
                    started_at=entry.started_at,
                    finished_at=entry.finished_at,
                    message=redact_log(entry.message),
                )
                for entry in entries[:limit]
            ],
        )

    def list_runs(
        self, tenant_id: str, workspace_id: int, workflow_id: int | None = None
    ) -> list[Run]:
        workspace = self.db.get(Workspace, workspace_id)
        if workspace is None or workspace.tenant_id != tenant_id:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workspace not found")
        if workflow_id is not None:
            workflow = self.db.get(Workflow, workflow_id)
            if (
                workflow is None
                or workflow.tenant_id != tenant_id
                or workflow.workspace_id != workspace_id
            ):
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND, detail="Workflow not found"
                )

        query = select(Run).where(Run.tenant_id == tenant_id, Run.workspace_id == workspace_id)
        if workflow_id is not None:
            query = query.where(Run.workflow_id == workflow_id)
        return list(self.db.scalars(query.order_by(Run.created_at.desc(), Run.id.desc())).all())

    def get(self, tenant_id: str, run_id: int) -> Run:
        run = self.db.get(Run, run_id)
        if run is None or run.tenant_id != tenant_id:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Run not found")
        return run
