import json

import pytest

from app.schemas.workflow import WorkflowDefinition, WorkflowNode
from app.services.dolphinscheduler_compiler import DolphinSchedulerCompiler, WorkflowCompileError


def test_compile_trino_and_quality_nodes_one_way() -> None:
    definition = WorkflowDefinition.model_validate(
        {
            "nodes": [
                {"id": "sql-1", "type": "trino_sql", "config": {"sql": "SELECT 1 AS id"}},
                {
                    "id": "quality-1",
                    "type": "quality_check",
                    "config": {"rule": "not_null", "dataset_asset_id": 7, "column": "id"},
                },
            ],
            "edges": [{"source": "sql-1", "target": "quality-1"}],
        }
    )

    compiled = DolphinSchedulerCompiler(12).compile(
        workflow_id=3,
        version=2,
        definition=definition,
        quality_table_resolver=lambda asset_id: f"iceberg.curated.asset_{asset_id}",
    )

    assert compiled.name == "dwlle-workflow-3-v2"
    assert len(compiled.nodes) == 2
    assert compiled.edges[0].source == "sql-1"
    sql_params = json.loads(str(compiled.nodes[0].task_definition["taskParams"]))
    quality_params = json.loads(str(compiled.nodes[1].task_definition["taskParams"]))
    assert sql_params == {
        "type": "TRINO",
        "datasource": 12,
        "sql": "SELECT 1 AS id",
        "sqlType": "0",
        "localParams": [],
        "udfs": "",
        "connParams": "",
        "displayRows": 10,
    }
    assert quality_params["type"] == "TRINO"
    assert '"id" IS NULL' in quality_params["sql"]
    assert 'FROM "iceberg"."curated"."asset_7"' in quality_params["sql"]
    assert "not_null quality check failed" in quality_params["sql"]


def test_compile_workflow_and_node_timeouts() -> None:
    definition = WorkflowDefinition.model_validate(
        {
            "nodes": [
                {
                    "id": "sql",
                    "type": "trino_sql",
                    "config": {"sql": "SELECT 1"},
                    "timeout_seconds": 300,
                }
            ],
            "edges": [],
            "timeout_seconds": 600,
        }
    )

    compiled = DolphinSchedulerCompiler(12).compile(
        workflow_id=1, version=1, definition=definition
    )

    assert compiled.timeout == 600
    task = compiled.nodes[0].task_definition
    assert task["timeoutFlag"] == "OPEN"
    assert task["timeoutNotifyStrategy"] == "FAILED"
    assert task["timeout"] == 5


def test_compile_rejects_sub_minute_node_timeout() -> None:
    definition = WorkflowDefinition.model_validate(
        {
            "nodes": [
                {
                    "id": "sql",
                    "type": "trino_sql",
                    "config": {"sql": "SELECT 1"},
                    "timeout_seconds": 30,
                }
            ],
            "edges": [],
        }
    )

    with pytest.raises(WorkflowCompileError, match="whole minutes"):
        DolphinSchedulerCompiler(12).compile(workflow_id=1, version=1, definition=definition)


def test_compile_rejects_unsupported_node() -> None:
    definition = WorkflowDefinition.model_construct(
        nodes=[WorkflowNode.model_construct(id="legacy", type="postgresql", config={})],
        edges=[],
    )

    with pytest.raises(WorkflowCompileError, match="Unsupported workflow node type"):
        DolphinSchedulerCompiler(12).compile(workflow_id=1, version=1, definition=definition)


def test_quality_without_table_binding_is_explicit_error() -> None:
    definition = WorkflowDefinition.model_validate(
        {
            "nodes": [
                {
                    "id": "quality",
                    "type": "quality_check",
                    "config": {"rule": "not_null", "dataset_asset_id": 7, "column": "id"},
                }
            ],
            "edges": [],
        }
    )

    with pytest.raises(WorkflowCompileError, match="table binding"):
        DolphinSchedulerCompiler(12).compile(workflow_id=1, version=1, definition=definition)


def test_compile_ctas_quality_failure_blocks_downstream_node() -> None:
    definition = WorkflowDefinition.model_validate(
        {
            "nodes": [
                {
                    "id": "ctas",
                    "type": "trino_sql",
                    "config": {
                        "sql": (
                            "CREATE TABLE iceberg.curated.ctas_check AS "
                            "SELECT CAST(NULL AS INTEGER) AS id"
                        )
                    },
                },
                {
                    "id": "quality",
                    "type": "quality_check",
                    "config": {"rule": "not_null", "dataset_asset_id": 7, "column": "id"},
                },
                {
                    "id": "downstream",
                    "type": "trino_sql",
                    "config": {"sql": "SELECT 1 AS downstream"},
                },
            ],
            "edges": [
                {"source": "ctas", "target": "quality"},
                {"source": "quality", "target": "downstream"},
            ],
        }
    )

    compiled = DolphinSchedulerCompiler(12).compile(
        workflow_id=3,
        version=2,
        definition=definition,
        quality_table_resolver=lambda _: "iceberg.curated.ctas_check",
    )

    ctas_params = json.loads(str(compiled.nodes[0].task_definition["taskParams"]))
    quality_params = json.loads(str(compiled.nodes[1].task_definition["taskParams"]))
    assert ctas_params["sql"].startswith("CREATE TABLE iceberg.curated.ctas_check AS")
    assert ctas_params["sqlType"] == "1"
    assert "not_null quality check failed" in quality_params["sql"]
    assert [(edge.source, edge.target) for edge in compiled.edges] == [
        ("ctas", "quality"),
        ("quality", "downstream"),
    ]
