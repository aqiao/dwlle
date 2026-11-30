from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Environment = Literal["development", "test", "production"]


class WorkspaceCreate(BaseModel):
    tenant_id: str = Field(min_length=2, max_length=80)
    workspace_key: str = Field(pattern=r"^[a-z][a-z0-9-]*$", min_length=2, max_length=50)
    name: str = Field(min_length=2, max_length=80)
    description: str = Field(default="", max_length=500)
    environment: Environment = "development"


class WorkspaceQuotaUpdate(BaseModel):
    max_concurrent_runs: int = Field(ge=1, le=1000)
    query_timeout_seconds: int = Field(ge=1, le=300)
    max_result_rows: int = Field(ge=1, le=1000)
    max_scan_bytes: int = Field(ge=1, le=1024**5)


class WorkspaceQuotaRead(WorkspaceQuotaUpdate):
    model_config = ConfigDict(from_attributes=True)

    workspace_id: int


class WorkspaceRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    tenant_id: str
    workspace_key: str
    name: str
    description: str
    environment: Environment
    created_at: datetime
    updated_at: datetime
