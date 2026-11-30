from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.clients.kubernetes_metrics import get_kubernetes_metrics_provider
from app.db import get_db
from app.dependencies import CurrentUser
from app.models.identity import Role
from app.schemas.observability import AlertEvaluationRequest, AlertRead
from app.schemas.workspace import Environment
from app.services.alert import AlertService
from app.services.identity import AuditService, AuthorizationService
from app.services.kubernetes_metrics import KubernetesMetricsProvider

router = APIRouter(prefix="/alerts", tags=["alerts"])


@router.get("", response_model=list[AlertRead])
def list_alerts(
    workspace_id: int,
    actor: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    environment: Environment | None = None,
) -> list[AlertRead]:
    workspace = AuthorizationService(db).require_workspace(actor, workspace_id, Role.VIEWER)
    alerts = AlertService(db).list_alerts(workspace.tenant_id, workspace.id, environment)
    return [AlertRead.model_validate(alert) for alert in alerts]


@router.post("/evaluate", response_model=list[AlertRead])
def evaluate_alerts(
    payload: AlertEvaluationRequest,
    actor: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    metrics_provider: Annotated[
        KubernetesMetricsProvider, Depends(get_kubernetes_metrics_provider)
    ],
) -> list[AlertRead]:
    workspace = AuthorizationService(db).require_workspace(
        actor, payload.workspace_id, Role.DEVELOPER
    )
    environment = payload.environment or workspace.environment
    alerts = AlertService(db).evaluate(
        workspace.tenant_id,
        workspace.id,
        environment,
        metrics_provider,
    )
    AuditService(db).record(
        actor,
        "alert.evaluate",
        tenant_id=workspace.tenant_id,
        workspace_id=workspace.id,
        resource_type="infrastructure_binding",
        resource_id=f"{workspace.id}:{environment}",
    )
    return [AlertRead.model_validate(alert) for alert in alerts]
