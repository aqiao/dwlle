from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.clients.dolphinscheduler import DolphinSchedulerGateway, get_dolphinscheduler_client
from app.db import get_db
from app.dependencies import CurrentUser
from app.models.identity import Role
from app.schemas.diagnosis import DiagnosisRead
from app.schemas.quality import QualityResultRead
from app.schemas.run import RunRead
from app.services.diagnosis import DiagnosisService
from app.services.identity import AuditService, AuthorizationService
from app.services.quality import QualityResultService
from app.services.run import RunService

router = APIRouter(tags=["runs"])


@router.post("/workflows/{workflow_id}/runs", response_model=RunRead, status_code=201)
def create_run(
    workflow_id: int,
    actor: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    ds_client: Annotated[DolphinSchedulerGateway, Depends(get_dolphinscheduler_client)],
) -> RunRead:
    workflow = AuthorizationService(db).require_workflow(actor, workflow_id, Role.DEVELOPER)
    run = RunService(db, ds_client).create(workflow.tenant_id, workflow_id)
    AuditService(db).record(
        actor,
        "run.create",
        tenant_id=workflow.tenant_id,
        workspace_id=workflow.workspace_id,
        resource_type="run",
        resource_id=run.id,
    )
    return RunRead.model_validate(run)


@router.post("/runs/{run_id}/retry", response_model=RunRead, status_code=201)
def retry_run(
    run_id: int,
    actor: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    ds_client: Annotated[DolphinSchedulerGateway, Depends(get_dolphinscheduler_client)],
) -> RunRead:
    original = AuthorizationService(db).require_run(actor, run_id, Role.DEVELOPER)
    run = RunService(db, ds_client).retry(original.tenant_id, run_id)
    AuditService(db).record(
        actor,
        "run.retry",
        tenant_id=original.tenant_id,
        workspace_id=original.workspace_id,
        resource_type="run",
        resource_id=run.id,
    )
    return RunRead.model_validate(run)


@router.get("/runs", response_model=list[RunRead])
def list_runs(
    workspace_id: int,
    actor: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    workflow_id: int | None = None,
) -> list[RunRead]:
    workspace = AuthorizationService(db).require_workspace(actor, workspace_id, Role.VIEWER)
    return [
        RunRead.model_validate(run)
        for run in RunService(db).list_runs(workspace.tenant_id, workspace_id, workflow_id)
    ]


@router.get("/runs/{run_id}", response_model=RunRead)
def get_run(
    run_id: int,
    actor: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> RunRead:
    run = AuthorizationService(db).require_run(actor, run_id, Role.VIEWER)
    return RunRead.model_validate(RunService(db).get(run.tenant_id, run_id))


@router.post("/runs/{run_id}/sync", response_model=RunRead)
def sync_run(
    run_id: int,
    actor: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    ds_client: Annotated[DolphinSchedulerGateway, Depends(get_dolphinscheduler_client)],
) -> RunRead:
    run = AuthorizationService(db).require_run(actor, run_id, Role.DEVELOPER)
    synced = RunService(db, ds_client).sync(run.tenant_id, run_id)
    AuditService(db).record(
        actor,
        "run.sync",
        tenant_id=run.tenant_id,
        workspace_id=run.workspace_id,
        resource_type="run",
        resource_id=run.id,
    )
    return RunRead.model_validate(synced)


@router.get("/runs/{run_id}/quality-results", response_model=list[QualityResultRead])
def list_quality_results(
    run_id: int,
    actor: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> list[QualityResultRead]:
    run = AuthorizationService(db).require_run(actor, run_id, Role.VIEWER)
    return [
        QualityResultRead.model_validate(result)
        for result in QualityResultService(db).list_for_run(run.tenant_id, run_id)
    ]


@router.get("/runs/{run_id}/diagnosis", response_model=DiagnosisRead)
def diagnose_run(
    run_id: int,
    actor: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> DiagnosisRead:
    run = AuthorizationService(db).require_run(actor, run_id, Role.VIEWER)
    return DiagnosisService(db).diagnose(run.tenant_id, run_id)
