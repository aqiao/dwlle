import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.schemas.workflow import WorkflowNode
from app.services.components import (
    COMPONENT_REGISTRY,
    ComponentValidationError,
    build_not_null_sql,
    validate_component_node,
)
from tests.conftest import auth_headers
from tests.test_scenarios_workflows import create_workspace


def test_registry_contains_only_alpha_components() -> None:
    assert set(COMPONENT_REGISTRY) == {"trino_sql", "quality_check"}
    assert COMPONENT_REGISTRY["trino_sql"].parameter_schema()["required"] == ["sql"]
    quality_schema = COMPONENT_REGISTRY["quality_check"].parameter_schema()
    assert quality_schema["properties"]["rule"]["enum"] == [
        "not_null",
        "unique",
        "row_count",
        "freshness",
    ]


def test_node_name_defaults_to_id_for_compatibility() -> None:
    node = WorkflowNode.model_validate(
        {"id": "sql-1", "type": "trino_sql", "config": {"sql": "SELECT 1"}}
    )

    assert node.name == "sql-1"
    assert node.inputs == []
    assert node.outputs == []


def test_quality_requires_matching_dataset_input() -> None:
    node = WorkflowNode.model_validate(
        {
            "id": "quality-1",
            "type": "quality_check",
            "config": {"rule": "not_null", "dataset_asset_id": 1, "column": "id"},
            "inputs": [2],
        }
    )

    with pytest.raises(ComponentValidationError, match="config.dataset_asset_id"):
        validate_component_node(node)


def test_quality_rejects_unsupported_rule() -> None:
    node = WorkflowNode.model_validate(
        {
            "id": "quality-1",
            "type": "quality_check",
            "config": {"rule": "unsupported", "dataset_asset_id": 1, "column": "id"},
            "inputs": [1],
        }
    )

    with pytest.raises(ComponentValidationError, match="Invalid config"):
        validate_component_node(node)


def test_trino_output_must_match_declared_output_asset() -> None:
    node = WorkflowNode.model_validate(
        {
            "id": "sql-1",
            "type": "trino_sql",
            "config": {"sql": "SELECT 1", "output_asset_id": 1},
            "outputs": [2],
        }
    )

    with pytest.raises(ComponentValidationError, match="config.output_asset_id"):
        validate_component_node(node)


def test_not_null_rule_builds_trino_sql() -> None:
    assert build_not_null_sql("iceberg.curated.orders", "order_id") == (
        "SELECT COUNT(*) AS not_null_violations\n"
        'FROM "iceberg"."curated"."orders"\n'
        'WHERE "order_id" IS NULL'
    )

    with pytest.raises(ValueError, match="Table name"):
        build_not_null_sql("curated.orders; DROP TABLE orders", "id")


def test_publish_integrates_component_validation(client: TestClient) -> None:
    workspace_id = create_workspace(client)
    workflow = client.post(
        "/api/v1/workflows",
        headers=auth_headers(),
        json={"workspace_id": workspace_id, "workflow_key": "invalid", "name": "非法节点"},
    )
    workflow_id = workflow.json()["id"]

    response = client.post(
        f"/api/v1/workflows/{workflow_id}/publish",
        headers=auth_headers(),
        json={
            "definition": {
                "nodes": [
                    {
                        "id": "quality-1",
                        "type": "quality_check",
                        "config": {
                            "rule": "not_null",
                            "dataset_asset_id": 1,
                            "column": "id",
                        },
                        "inputs": [],
                    }
                ],
                "edges": [],
            }
        },
    )

    assert response.status_code == 422
    assert response.json()["detail"] == "Invalid input count for node quality-1"
    versions = client.get(
        f"/api/v1/workflows/{workflow_id}/versions", headers=auth_headers()
    )
    assert versions.json() == []


def test_unknown_node_type_is_rejected() -> None:
    with pytest.raises(ValidationError):
        WorkflowNode.model_validate({"id": "legacy", "type": "mysql", "config": {}})
