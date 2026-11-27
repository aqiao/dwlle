from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue, field_validator

from app.schemas.workspace import Environment
from app.services.query_validation import validate_interactive_sql


class QueryCreate(BaseModel):
    workspace_id: int = Field(gt=0)
    environment: Environment = "development"
    sql: str = Field(min_length=1, max_length=100_000)
    max_rows: int = Field(default=100, ge=1, le=1000)

    @field_validator("sql")
    @classmethod
    def sql_must_be_interactive_select(cls, value: str) -> str:
        validate_interactive_sql(value)
        return value


class QueryColumnRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    name: str
    type: str


class QueryRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    query_id: str
    status: Literal["succeeded", "failed"]
    columns: list[QueryColumnRead]
    rows: list[list[JsonValue]]
    row_count: int
    error_summary: str
    elapsed_ms: int
