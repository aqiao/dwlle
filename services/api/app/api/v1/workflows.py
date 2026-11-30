from typing import Annotated

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.clients.dolphinscheduler import DolphinSchedulerGateway, get_dolphinscheduler_client
from app.db import get_db
from app.dependencies import CurrentUser
from app.models.identity import Role
from app.schemas.workflow import (
    WorkflowCreate,
    WorkflowFromTemplateRead,
    WorkflowPublish,
    WorkflowRead,
    WorkflowRollback,
    WorkflowSchedule,
    WorkflowTemplateCreate,
    WorkflowVersionRead,
)
from app.services.data_asset import DataAssetService
from app.services.dolphinscheduler_compiler import (
    DolphinSchedulerCompiler,
    get_dolphinscheduler_compiler,
)
from app.services.identity import AuditService, AuthorizationService
from app.services.workflow import WorkflowService

router = APIRouter(prefix="/workflows", tags=["workflows"])
template_router = APIRouter(prefix="/workflow-templates", tags=["workflow-templates"])


@router.post("", response_model=WorkflowRead, status_code=status.HTTP_201_CREATED)
def create_workflow(
    payload: WorkflowCreate,
    actor: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> WorkflowRead:
    workspace = AuthorizationService(db).require_workspace(
        actor, payload.workspace_id, Role.DEVELOPER
    )
    workflow = WorkflowService(db).create(workspace.tenant_id, payload)
    AuditService(db).record(
        actor,
        "workflow.create",
        tenant_id=workspace.tenant_id,
        workspace_id=workspace.id,
        resource_type="workflow",
        resource_id=workflow.id,
    )
    return WorkflowRead.model_validate(workflow)


@template_router.post(
    "/trino-ctas-quality/workflows",
    response_model=WorkflowFromTemplateRead,
    status_code=status.HTTP_201_CREATED,
)
def create_workflow_from_trino_ctas_quality_template(
    payload: WorkflowTemplateCreate,
    actor: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> WorkflowFromTemplateRead:
    workspace = AuthorizationService(db).require_workspace(
        actor, payload.workspace_id, Role.DEVELOPER
    )
    workflow, definition = WorkflowService(db).create_from_trino_ctas_quality_template(
        workspace.tenant_id, payload
    )
    AuditService(db).record(
        actor,
        "workflow.create_from_template",
        tenant_id=workspace.tenant_id,
        workspace_id=workspace.id,
        resource_type="workflow",
        resource_id=workflow.id,
    )
    return WorkflowFromTemplateRead(
        workflow=WorkflowRead.model_validate(workflow), definition=definition
    )


@router.get("", response_model=list[WorkflowRead])
def list_workflows(
    workspace_id: int,
    actor: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> list[WorkflowRead]:
    workspace = AuthorizationService(db).require_workspace(actor, workspace_id, Role.VIEWER)
    return [
        WorkflowRead.model_validate(workflow)
        for workflow in WorkflowService(db).list_workflows(workspace.tenant_id, workspace_id)
    ]


@router.get("/{workflow_id}", response_model=WorkflowRead)
def get_workflow(
    workflow_id: int,
    actor: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> WorkflowRead:
    workflow = AuthorizationService(db).require_workflow(actor, workflow_id, Role.VIEWER)
    return WorkflowRead.model_validate(WorkflowService(db).get(workflow.tenant_id, workflow_id))


@router.post("/{workflow_id}/publish", response_model=WorkflowVersionRead)
def publish_workflow(
    workflow_id: int,
    payload: WorkflowPublish,
    actor: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    ds_client: Annotated[DolphinSchedulerGateway, Depends(get_dolphinscheduler_client)],
    compiler: Annotated[DolphinSchedulerCompiler, Depends(get_dolphinscheduler_compiler)],
) -> WorkflowVersionRead:
    workflow = AuthorizationService(db).require_workflow(actor, workflow_id, Role.DEVELOPER)

    def resolve_quality_table(asset_id: int) -> str:
        return DataAssetService(db).quality_table_reference(
            workflow.tenant_id, workflow.workspace_id, asset_id, workflow.environment
        )

    version = WorkflowService(db, ds_client, compiler).publish(
        workflow.tenant_id,
        workflow_id,
        payload.definition,
        quality_table_resolver=resolve_quality_table,
    )
    AuditService(db).record(
        actor,
        "workflow.publish",
        tenant_id=workflow.tenant_id,
        workspace_id=workflow.workspace_id,
        resource_type="workflow_version",
        resource_id=version.id,
    )
    return WorkflowVersionRead.model_validate(version)


@router.put("/{workflow_id}/schedule", response_model=WorkflowRead)
def set_workflow_schedule(
    workflow_id: int,
    payload: WorkflowSchedule,
    actor: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    ds_client: Annotated[DolphinSchedulerGateway, Depends(get_dolphinscheduler_client)],
) -> WorkflowRead:
    workflow = AuthorizationService(db).require_workflow(actor, workflow_id, Role.DEVELOPER)
    updated = WorkflowService(db, ds_client).set_schedule(
        workflow.tenant_id, workflow_id, payload.schedule
    )
    AuditService(db).record(
        actor,
        "workflow.schedule",
        tenant_id=workflow.tenant_id,
        workspace_id=workflow.workspace_id,
        resource_type="workflow",
        resource_id=workflow.id,
    )
    return WorkflowRead.model_validate(updated)


@router.post("/{workflow_id}/rollback", response_model=WorkflowVersionRead)
def rollback_workflow(
    workflow_id: int,
    payload: WorkflowRollback,
    actor: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    ds_client: Annotated[DolphinSchedulerGateway, Depends(get_dolphinscheduler_client)],
    compiler: Annotated[DolphinSchedulerCompiler, Depends(get_dolphinscheduler_compiler)],
) -> WorkflowVersionRead:
    workflow = AuthorizationService(db).require_workflow(actor, workflow_id, Role.DEVELOPER)

    def resolve_quality_table(asset_id: int) -> str:
        return DataAssetService(db).quality_table_reference(
            workflow.tenant_id, workflow.workspace_id, asset_id, workflow.environment
        )

    version = WorkflowService(db, ds_client, compiler).rollback(
        workflow.tenant_id,
        workflow_id,
        payload.target_version,
        quality_table_resolver=resolve_quality_table,
    )
    AuditService(db).record(
        actor,
        "workflow.rollback",
        tenant_id=workflow.tenant_id,
        workspace_id=workflow.workspace_id,
        resource_type="workflow_version",
        resource_id=version.id,
    )
    return WorkflowVersionRead.model_validate(version)


@router.get("/{workflow_id}/versions", response_model=list[WorkflowVersionRead])
def list_workflow_versions(
    workflow_id: int,
    actor: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> list[WorkflowVersionRead]:
    workflow = AuthorizationService(db).require_workflow(actor, workflow_id, Role.VIEWER)
    return [
        WorkflowVersionRead.model_validate(version)
        for version in WorkflowService(db).list_versions(workflow.tenant_id, workflow_id)
    ]
