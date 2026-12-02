from typing import Annotated, cast

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy.orm import Session

from app.config import settings
from app.db import get_db
from app.dependencies import CurrentUser
from app.models.data_asset import DataAsset
from app.models.identity import Role, User
from app.schemas.data_asset import (
    ConnectionTestRead,
    DataAssetBindingRead,
    DataAssetBindingUpsert,
    DataAssetCreate,
    DataAssetRead,
    DatasetPreviewRead,
    DatasetSchemaRead,
)
from app.schemas.workspace import Environment
from app.services.connection_test import ConnectionTestService
from app.services.data_asset import DataAssetService
from app.services.dataset import DatasetService
from app.services.identity import AuditService, AuthorizationService
from app.services.secrets import SecretProvider, get_secret_provider
from app.services.trino import TrinoClientProtocol

router = APIRouter(prefix="/dataassets", tags=["dataassets"])


def get_dataset_service(
    request: Request, db: Annotated[Session, Depends(get_db)]
) -> DatasetService:
    return DatasetService(
        db,
        cast(TrinoClientProtocol, request.app.state.trino_read_client),
        timeout_seconds=settings.trino_timeout_seconds,
    )


DatasetServiceDependency = Annotated[DatasetService, Depends(get_dataset_service)]


def _authorized_asset(
    db: Session, actor: User, asset_id: int, minimum_role: Role
) -> DataAsset:
    asset = DataAssetService(db).get(asset_id)
    AuthorizationService(db).require_workspace(actor, asset.workspace_id, minimum_role)
    return asset


@router.post("", response_model=DataAssetRead, status_code=status.HTTP_201_CREATED)
def create_data_asset(
    payload: DataAssetCreate,
    actor: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> DataAssetRead:
    workspace = AuthorizationService(db).require_workspace(
        actor, payload.workspace_id, Role.DEVELOPER
    )
    asset = DataAssetService(db).create(workspace.tenant_id, payload)
    AuditService(db).record(
        actor,
        "data_asset.create",
        tenant_id=workspace.tenant_id,
        workspace_id=workspace.id,
        resource_type="data_asset",
        resource_id=asset.id,
    )
    return DataAssetRead.model_validate(asset)


@router.get("", response_model=list[DataAssetRead])
def list_data_assets(
    workspace_id: int,
    actor: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> list[DataAssetRead]:
    workspace = AuthorizationService(db).require_workspace(actor, workspace_id, Role.VIEWER)
    return [
        DataAssetRead.model_validate(asset)
        for asset in DataAssetService(db).list_assets(workspace.tenant_id, workspace_id)
    ]


@router.get("/{asset_id}/schema", response_model=DatasetSchemaRead)
def get_dataset_schema(
    asset_id: int,
    actor: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    service: DatasetServiceDependency,
    environment: Environment = "development",
) -> DatasetSchemaRead:
    asset = _authorized_asset(db, actor, asset_id, Role.VIEWER)
    return service.schema(asset.id, environment)


@router.get("/{asset_id}/preview", response_model=DatasetPreviewRead)
def get_dataset_preview(
    asset_id: int,
    actor: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    service: DatasetServiceDependency,
    environment: Environment = "development",
    limit: Annotated[int, Query(ge=1, le=1000)] = 100,
) -> DatasetPreviewRead:
    asset = _authorized_asset(db, actor, asset_id, Role.VIEWER)
    return service.preview(asset.id, environment, limit)


@router.get("/{asset_id}", response_model=DataAssetRead)
def get_data_asset(
    asset_id: int,
    actor: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> DataAssetRead:
    asset = _authorized_asset(db, actor, asset_id, Role.VIEWER)
    return DataAssetRead.model_validate(asset)


@router.post("/{asset_id}/connection-test", response_model=ConnectionTestRead)
def test_data_asset_connection(
    asset_id: int,
    actor: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    secret_provider: Annotated[SecretProvider, Depends(get_secret_provider)],
    environment: Environment = "development",
) -> ConnectionTestRead:
    asset = _authorized_asset(db, actor, asset_id, Role.DEVELOPER)
    result = ConnectionTestService(db, secret_provider).test(asset, environment)
    AuditService(db).record(
        actor,
        "data_asset.connection_test",
        outcome="success" if result.status == "succeeded" else "failure",
        tenant_id=asset.tenant_id,
        workspace_id=asset.workspace_id,
        resource_type="data_asset",
        resource_id=asset.id,
    )
    return result


@router.put("/{asset_id}/bindings/{environment}", response_model=DataAssetBindingRead)
def put_data_asset_binding(
    asset_id: int,
    environment: Environment,
    payload: DataAssetBindingUpsert,
    actor: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> DataAssetBindingRead:
    asset = _authorized_asset(db, actor, asset_id, Role.DEVELOPER)
    binding = DataAssetService(db).upsert_binding(
        asset.tenant_id, asset.id, environment, payload
    )
    AuditService(db).record(
        actor,
        "data_asset.binding.upsert",
        tenant_id=asset.tenant_id,
        workspace_id=asset.workspace_id,
        resource_type="data_asset_binding",
        resource_id=binding.id,
    )
    return DataAssetBindingRead.model_validate(binding)


@router.get("/{asset_id}/bindings", response_model=list[DataAssetBindingRead])
def list_data_asset_bindings(
    asset_id: int,
    actor: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> list[DataAssetBindingRead]:
    asset = _authorized_asset(db, actor, asset_id, Role.VIEWER)
    return [
        DataAssetBindingRead.model_validate(binding)
        for binding in DataAssetService(db).list_bindings(asset.tenant_id, asset.id)
    ]
