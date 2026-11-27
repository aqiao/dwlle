import re

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.data_asset import DataAsset, DataAssetBinding
from app.models.workspace import Workspace
from app.schemas.data_asset import DataAssetBindingUpsert, DataAssetCreate
from app.schemas.workspace import Environment

SENSITIVE_KEY_PARTS = frozenset(
    {"password", "passwd", "pwd", "secret", "token", "credential", "credentials"}
)
SENSITIVE_KEYS = frozenset({"api_key", "access_key", "private_key"})
KEY_SEPARATOR = re.compile(r"[^a-z0-9]+")


def _contains_inline_credentials(value: object) -> bool:
    if isinstance(value, dict):
        for key, nested in value.items():
            normalized = KEY_SEPARATOR.sub("_", str(key).lower()).strip("_")
            parts = set(normalized.split("_"))
            if normalized in SENSITIVE_KEYS or parts & SENSITIVE_KEY_PARTS:
                return True
            if _contains_inline_credentials(nested):
                return True
    elif isinstance(value, list):
        return any(_contains_inline_credentials(item) for item in value)
    return False


def _require_reference_only(config: dict[str, object]) -> None:
    if _contains_inline_credentials(config):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Inline credentials are not allowed; use secret_ref",
        )


class DataAssetService:
    def __init__(self, db: Session) -> None:
        self.db = db

    def create(self, tenant_id: str, payload: DataAssetCreate) -> DataAsset:
        workspace = self.db.get(Workspace, payload.workspace_id)
        if workspace is None or workspace.tenant_id != tenant_id:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workspace not found")
        if payload.asset_type == "file":
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="File assets are reserved and cannot be created",
            )
        _require_reference_only(payload.config)
        existing = self.db.scalar(
            select(DataAsset).where(
                DataAsset.tenant_id == tenant_id,
                DataAsset.workspace_id == payload.workspace_id,
                DataAsset.asset_key == payload.asset_key,
            )
        )
        if existing is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT, detail="Data asset key already exists"
            )

        asset = DataAsset(
            tenant_id=tenant_id,
            workspace_id=payload.workspace_id,
            asset_key=payload.asset_key,
            name=payload.name,
            asset_type=payload.asset_type,
            description=payload.description,
            owner=payload.owner,
            tags=payload.tags,
            config=payload.config,
        )
        self.db.add(asset)
        self.db.commit()
        self.db.refresh(asset)
        return asset

    def list_assets(self, tenant_id: str, workspace_id: int) -> list[DataAsset]:
        return list(
            self.db.scalars(
                select(DataAsset)
                .where(DataAsset.tenant_id == tenant_id, DataAsset.workspace_id == workspace_id)
                .order_by(DataAsset.name, DataAsset.id)
            ).all()
        )

    def get(self, asset_id: int) -> DataAsset:
        asset = self.db.get(DataAsset, asset_id)
        if asset is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Data asset not found"
            )
        return asset

    def get_for_tenant(self, tenant_id: str, asset_id: int) -> DataAsset:
        asset = self.get(asset_id)
        if asset.tenant_id != tenant_id:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Data asset not found"
            )
        return asset

    def upsert_binding(
        self,
        tenant_id: str,
        asset_id: int,
        environment: Environment,
        payload: DataAssetBindingUpsert,
    ) -> DataAssetBinding:
        asset = self.get_for_tenant(tenant_id, asset_id)
        _require_reference_only(payload.connection_config)
        binding = self.db.scalar(
            select(DataAssetBinding).where(
                DataAssetBinding.asset_id == asset.id,
                DataAssetBinding.environment == environment,
            )
        )
        if binding is None:
            binding = DataAssetBinding(asset_id=asset.id, environment=environment)
            self.db.add(binding)
        binding.secret_ref = payload.secret_ref
        binding.catalog = payload.catalog
        binding.database_name = payload.database_name
        binding.table_name = payload.table_name
        binding.connection_config = payload.connection_config
        self.db.commit()
        self.db.refresh(binding)
        return binding

    def list_bindings(self, tenant_id: str, asset_id: int) -> list[DataAssetBinding]:
        asset = self.get_for_tenant(tenant_id, asset_id)
        return list(
            self.db.scalars(
                select(DataAssetBinding)
                .where(DataAssetBinding.asset_id == asset.id)
                .order_by(DataAssetBinding.environment, DataAssetBinding.id)
            ).all()
        )

    def quality_table_reference(
        self, tenant_id: str, workspace_id: int, asset_id: int, environment: str
    ) -> str:
        asset = self.get_for_tenant(tenant_id, asset_id)
        if asset.workspace_id != workspace_id or asset.asset_type != "dataset":
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Quality checks require a DatasetAsset in the same Workspace",
            )
        binding = self.db.scalar(
            select(DataAssetBinding).where(
                DataAssetBinding.asset_id == asset.id,
                DataAssetBinding.environment == environment,
            )
        )
        if binding is None or not all(
            (binding.catalog, binding.database_name, binding.table_name)
        ):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"DatasetAsset has no complete table binding for {environment}",
            )
        return f"{binding.catalog}.{binding.database_name}.{binding.table_name}"
