from datetime import datetime
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.schemas.workspace import Environment


class WorkflowNode(BaseModel):
    id: str = Field(min_length=1, max_length=80)
    type: Literal["trino_sql", "quality_check"]
    name: str = Field(default="", max_length=80)
    config: dict[str, object] = Field(default_factory=dict)
    timeout_seconds: int | None = Field(default=None, gt=0)
    inputs: list[Annotated[int, Field(gt=0)]] = Field(default_factory=list)
    outputs: list[Annotated[int, Field(gt=0)]] = Field(default_factory=list)

    @model_validator(mode="after")
    def default_name_to_id(self) -> Self:
        if not self.name:
            self.name = self.id
        return self


class WorkflowEdge(BaseModel):
    source: str
    target: str


class WorkflowDefinition(BaseModel):
    nodes: list[WorkflowNode] = Field(default_factory=list)
    edges: list[WorkflowEdge] = Field(default_factory=list)
    timeout_seconds: int | None = Field(default=None, gt=0)


class WorkflowCreate(BaseModel):
    workspace_id: int = Field(gt=0)
    scenario_id: int | None = Field(default=None, gt=0)
    workflow_key: str = Field(pattern=r"^[a-z][a-z0-9-]*$", min_length=2, max_length=50)
    name: str = Field(min_length=2, max_length=80)
    description: str = Field(default="", max_length=500)
    schedule: str = Field(default="manual", max_length=80)
    owner: str = Field(default="", max_length=80)
    environment: Environment = "development"


class WorkflowTemplateCreate(WorkflowCreate):
    dataset_asset_id: int = Field(gt=0)
    source_table: str = Field(min_length=1, max_length=400)
    target_table: str = Field(min_length=1, max_length=400)
    column: str = Field(min_length=1, max_length=128)


class WorkflowPublish(BaseModel):
    definition: WorkflowDefinition


class WorkflowRollback(BaseModel):
    target_version: int = Field(gt=0)


class WorkflowSchedule(BaseModel):
    schedule: str = Field(min_length=1, max_length=80)


class WorkflowRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    tenant_id: str
    workspace_id: int
    scenario_id: int | None
    workflow_key: str
    name: str
    description: str
    schedule: str
    owner: str
    environment: Environment
    status: Literal["draft", "published", "paused"]
    current_version: int
    created_at: datetime
    updated_at: datetime


class WorkflowFromTemplateRead(BaseModel):
    workflow: WorkflowRead
    definition: WorkflowDefinition


class WorkflowVersionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    workflow_id: int
    version: int
    definition: WorkflowDefinition
    external_workflow_code: int | None
    status: Literal["draft", "published", "archived"]
    published_at: datetime
