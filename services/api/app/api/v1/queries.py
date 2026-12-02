from typing import Annotated, cast

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app.db import get_db
from app.dependencies import CurrentUser
from app.models.identity import Role
from app.schemas.query import QueryCreate, QueryRead
from app.services.identity import AuditService, AuthorizationService
from app.services.query import QueryService
from app.services.quota import WorkspaceQuotaService

router = APIRouter(prefix="/queries", tags=["queries"])


def get_query_service(request: Request) -> QueryService:
    return cast(QueryService, request.app.state.query_service)


QueryServiceDependency = Annotated[QueryService, Depends(get_query_service)]


@router.post("", response_model=QueryRead)
def execute_query(
    payload: QueryCreate,
    actor: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    service: QueryServiceDependency,
) -> QueryRead:
    workspace = AuthorizationService(db).require_workspace(
        actor, payload.workspace_id, Role.DEVELOPER
    )
    quota = WorkspaceQuotaService(db).get(workspace.id)
    result = service.execute(
        workspace.tenant_id,
        payload,
        query_timeout_seconds=quota.query_timeout_seconds,
        max_result_rows=quota.max_result_rows,
        max_scan_bytes=quota.max_scan_bytes,
    )
    AuditService(db).record(
        actor,
        "query.execute",
        outcome="success" if result.status == "succeeded" else "failure",
        tenant_id=workspace.tenant_id,
        workspace_id=workspace.id,
        resource_type="query",
        resource_id=result.query_id,
    )
    return QueryRead.model_validate(result)


@router.get("", response_model=list[QueryRead])
def list_queries(
    workspace_id: int,
    actor: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    service: QueryServiceDependency,
) -> list[QueryRead]:
    workspace = AuthorizationService(db).require_workspace(actor, workspace_id, Role.VIEWER)
    return [
        QueryRead.model_validate(result)
        for result in service.list_history(workspace.tenant_id, workspace.id)
    ]
