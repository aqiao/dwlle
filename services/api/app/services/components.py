import re
from dataclasses import dataclass
from typing import Literal, Self, cast

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from app.schemas.workflow import WorkflowNode
from app.services.query_validation import validate_workflow_sql

_COMPONENT_NAME_PATTERN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


class ComponentValidationError(ValueError):
    pass


class TrinoSqlConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sql: str = Field(min_length=1, max_length=100_000)
    output_asset_id: int | None = Field(default=None, gt=0)

    @field_validator("sql")
    @classmethod
    def sql_must_be_supported_workflow_statement(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("SQL must not be blank")
        validate_workflow_sql(value)
        return value


class QualityCheckConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rule: Literal["not_null", "unique", "row_count", "freshness"]
    dataset_asset_id: int = Field(gt=0, strict=True)
    column: str | None = Field(default=None, min_length=1, max_length=128)
    threshold: int = Field(default=0, ge=0, strict=True)
    lookback_seconds: int | None = Field(default=None, gt=0, strict=True)

    @field_validator("column")
    @classmethod
    def column_must_be_identifier(cls, value: str | None) -> str | None:
        if value is not None and not _COMPONENT_NAME_PATTERN.fullmatch(value):
            raise ValueError("Column must be an unquoted SQL identifier")
        return value

    @model_validator(mode="after")
    def rule_fields_are_complete(self) -> Self:
        if self.rule in {"not_null", "unique", "freshness"} and self.column is None:
            raise ValueError(f"{self.rule} requires column")
        if self.rule == "freshness" and self.lookback_seconds is None:
            raise ValueError("freshness requires lookback_seconds")
        return self


@dataclass(frozen=True)
class ComponentDefinition:
    node_type: Literal["trino_sql", "quality_check"]
    version: str
    engine: Literal["trino"]
    config_model: type[BaseModel]
    min_inputs: int
    max_inputs: int | None
    min_outputs: int
    max_outputs: int
    input_asset_types: frozenset[str]
    output_asset_types: frozenset[str]

    def parameter_schema(self) -> dict[str, object]:
        return cast(dict[str, object], self.config_model.model_json_schema())


COMPONENT_REGISTRY = {
    definition.node_type: definition
    for definition in (
        ComponentDefinition(
            node_type="trino_sql",
            version="1.0.0",
            engine="trino",
            config_model=TrinoSqlConfig,
            min_inputs=0,
            max_inputs=None,
            min_outputs=0,
            max_outputs=1,
            input_asset_types=frozenset({"dataset"}),
            output_asset_types=frozenset({"dataset"}),
        ),
        ComponentDefinition(
            node_type="quality_check",
            version="1.0.0",
            engine="trino",
            config_model=QualityCheckConfig,
            min_inputs=1,
            max_inputs=1,
            min_outputs=0,
            max_outputs=0,
            input_asset_types=frozenset({"dataset"}),
            output_asset_types=frozenset(),
        ),
    )
}


def validate_component_node(node: WorkflowNode) -> BaseModel:
    definition = COMPONENT_REGISTRY.get(node.type)
    if definition is None:
        raise ComponentValidationError(f"Unsupported component type: {node.type}")
    try:
        config = definition.config_model.model_validate(node.config)
    except ValidationError as error:
        details = "; ".join(
            f"{'.'.join(str(part) for part in issue['loc'])}: {issue['msg']}"
            for issue in error.errors()
        )
        raise ComponentValidationError(
            f"Invalid config for node {node.id}: {details}"
        ) from error

    input_count = len(node.inputs)
    if input_count < definition.min_inputs or (
        definition.max_inputs is not None and input_count > definition.max_inputs
    ):
        raise ComponentValidationError(f"Invalid input count for node {node.id}")
    if not definition.min_outputs <= len(node.outputs) <= definition.max_outputs:
        raise ComponentValidationError(f"Invalid output count for node {node.id}")
    if len(node.inputs) != len(set(node.inputs)) or len(node.outputs) != len(set(node.outputs)):
        raise ComponentValidationError(f"Duplicate asset reference on node {node.id}")

    if isinstance(config, TrinoSqlConfig):
        if config.output_asset_id is not None and node.outputs != [config.output_asset_id]:
            raise ComponentValidationError(
                f"Node {node.id} outputs must match config.output_asset_id"
            )
    elif isinstance(config, QualityCheckConfig) and node.inputs != [config.dataset_asset_id]:
        raise ComponentValidationError(
            f"Node {node.id} inputs must contain config.dataset_asset_id"
        )
    return config


def build_not_null_sql(table_name: str, column: str) -> str:
    if not _COMPONENT_NAME_PATTERN.fullmatch(column):
        raise ValueError("Column must be an unquoted SQL identifier")
    parts = table_name.split(".")
    if not parts or any(not _COMPONENT_NAME_PATTERN.fullmatch(part) for part in parts):
        raise ValueError("Table name must be an unquoted, optionally qualified SQL identifier")
    qualified_table = ".".join(f'"{part}"' for part in parts)
    return (
        f"SELECT COUNT(*) AS not_null_violations\n"
        f"FROM {qualified_table}\n"
        f'WHERE "{column}" IS NULL'
    )
