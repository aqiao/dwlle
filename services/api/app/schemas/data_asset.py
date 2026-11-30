from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue

from app.schemas.workspace import Environment

AssetType = Literal["datasource", "dataset", "file"]


class DataAssetCreate(BaseModel):
    workspace_id: int = Field(gt=0)
    asset_key: str = Field(pattern=r"^[a-z][a-z0-9-]*$", min_length=2, max_length=50)
    name: str = Field(min_length=2, max_length=80)
    asset_type: AssetType
    description: str = Field(default="", max_length=500)
    owner: str = Field(default="", max_length=80)
    tags: list[str] = Field(default_factory=list)
    config: dict[str, object] = Field(default_factory=dict)


class DataAssetRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    tenant_id: str
    workspace_id: int
    asset_key: str
    name: str
    asset_type: AssetType
    description: str
    owner: str
    tags: list[str]
    config: dict[str, object]
    created_at: datetime
    updated_at: datetime


class ConnectionTestRead(BaseModel):
    status: Literal["succeeded", "failed"]
    summary: str


class DataAssetBindingUpsert(BaseModel):
    secret_ref: str = Field(default="", max_length=500)
    catalog: str = Field(default="", max_length=120)
    database_name: str = Field(default="", max_length=120)
    table_name: str = Field(default="", max_length=255)
    connection_config: dict[str, object] = Field(default_factory=dict)


class DataAssetBindingRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    asset_id: int
    environment: Environment
    secret_ref: str
    catalog: str
    database_name: str
    table_name: str
    connection_config: dict[str, object]
    created_at: datetime
    updated_at: datetime


class DatasetColumnRead(BaseModel):
    name: str
    type: str
    nullable: bool


class DatasetSchemaRead(BaseModel):
    columns: list[DatasetColumnRead]


class DatasetPreviewRead(BaseModel):
    columns: list[DatasetColumnRead]
    rows: list[list[JsonValue]]
    row_count: int
