from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.workspace import Environment

AlertType = Literal["cpu", "memory", "run_failed", "run_duration", "row_count"]


class InfrastructureBindingUpsert(BaseModel):
    namespace: str = Field(
        min_length=1,
        max_length=63,
        pattern=r"^[a-z0-9]([-a-z0-9]*[a-z0-9])?$",
    )
    cpu_threshold_percent: float = Field(default=80.0, gt=0, le=100)
    memory_threshold_percent: float = Field(default=80.0, gt=0, le=100)
    run_duration_threshold_seconds: int = Field(default=3600, ge=1, le=31_536_000)
    row_count_threshold: int = Field(default=1, ge=0, le=9_223_372_036_854_775_807)


class InfrastructureBindingRead(InfrastructureBindingUpsert):
    model_config = ConfigDict(from_attributes=True)

    id: int
    workspace_id: int
    environment: Environment
    created_at: datetime
    updated_at: datetime


class AlertEvaluationRequest(BaseModel):
    workspace_id: int = Field(gt=0)
    environment: Environment | None = None


class AlertRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    tenant_id: str
    workspace_id: int
    environment: Environment
    alert_type: AlertType
    message: str
    observed_value: float
    threshold_value: float
    run_id: int | None
    quality_result_id: int | None
    dataset_asset_id: int | None
    created_at: datetime
    updated_at: datetime
