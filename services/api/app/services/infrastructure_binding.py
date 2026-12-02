from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.observability import InfrastructureBinding
from app.models.workspace import Workspace
from app.schemas.observability import InfrastructureBindingUpsert


class InfrastructureBindingService:
    def __init__(self, db: Session) -> None:
        self.db = db

    def get(self, tenant_id: str, workspace_id: int, environment: str) -> InfrastructureBinding:
        self._workspace(tenant_id, workspace_id)
        binding = self.db.scalar(
            select(InfrastructureBinding).where(
                InfrastructureBinding.workspace_id == workspace_id,
                InfrastructureBinding.environment == environment,
            )
        )
        if binding is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Infrastructure binding not found for {environment}",
            )
        return binding

    def upsert(
        self,
        tenant_id: str,
        workspace_id: int,
        environment: str,
        payload: InfrastructureBindingUpsert,
    ) -> InfrastructureBinding:
        self._workspace(tenant_id, workspace_id)
        binding = self.db.scalar(
            select(InfrastructureBinding).where(
                InfrastructureBinding.workspace_id == workspace_id,
                InfrastructureBinding.environment == environment,
            )
        )
        if binding is None:
            binding = InfrastructureBinding(workspace_id=workspace_id, environment=environment)
            self.db.add(binding)
        binding.namespace = payload.namespace
        binding.cpu_threshold_percent = payload.cpu_threshold_percent
        binding.memory_threshold_percent = payload.memory_threshold_percent
        binding.run_duration_threshold_seconds = payload.run_duration_threshold_seconds
        binding.row_count_threshold = payload.row_count_threshold
        self.db.commit()
        self.db.refresh(binding)
        return binding

    def _workspace(self, tenant_id: str, workspace_id: int) -> Workspace:
        workspace = self.db.get(Workspace, workspace_id)
        if workspace is None or workspace.tenant_id != tenant_id:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workspace not found")
        return workspace
