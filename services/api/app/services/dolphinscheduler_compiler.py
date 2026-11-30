import json
import re
from collections.abc import Callable
from dataclasses import dataclass

from app.clients.dolphinscheduler import (
    DolphinSchedulerConfigurationError,
    DSWorkflowDefinition,
    DSWorkflowEdge,
    DSWorkflowNode,
)
from app.config import settings
from app.schemas.workflow import WorkflowDefinition, WorkflowNode

QualityTableResolver = Callable[[int], str]
_IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


class WorkflowCompileError(Exception):
    pass


@dataclass
class DolphinSchedulerCompiler:
    datasource_id: int

    def compile(
        self,
        *,
        workflow_id: int,
        version: int,
        definition: WorkflowDefinition,
        quality_table_resolver: QualityTableResolver | None = None,
    ) -> DSWorkflowDefinition:
        if self.datasource_id <= 0:
            raise DolphinSchedulerConfigurationError(
                "DolphinScheduler Trino datasource ID must be configured"
            )
        if not definition.nodes:
            raise WorkflowCompileError("Workflow must contain at least one node")
        nodes = [
            DSWorkflowNode(
                node_id=node.id,
                task_definition=self._task_definition(node, quality_table_resolver),
            )
            for node in definition.nodes
        ]
        return DSWorkflowDefinition(
            name=f"dwlle-workflow-{workflow_id}-v{version}",
            description=f"dwlle WorkflowVersion {workflow_id}/{version}; one-way compiled",
            nodes=nodes,
            edges=[
                DSWorkflowEdge(source=edge.source, target=edge.target) for edge in definition.edges
            ],
            timeout=definition.timeout_seconds or 0,
        )

    def _task_definition(
        self,
        node: WorkflowNode,
        quality_table_resolver: QualityTableResolver | None,
    ) -> dict[str, object]:
        if node.type == "trino_sql":
            sql = self._required_string(node.config.get("sql"), "trino_sql.config.sql")
        elif node.type == "quality_check":
            sql = self._quality_sql(node, quality_table_resolver)
        else:
            raise WorkflowCompileError(f"Unsupported workflow node type: {node.type}")
        name = getattr(node, "name", node.id)
        if not isinstance(name, str) or not name.strip():
            name = node.id
        timeout_seconds = node.timeout_seconds
        if timeout_seconds is not None and timeout_seconds % 60 != 0:
            raise WorkflowCompileError("Workflow node timeout_seconds must be whole minutes")
        task_params = {
            "type": "TRINO",
            "datasource": self.datasource_id,
            "sql": sql,
            "sqlType": "0" if re.match(r"^\s*(SELECT|WITH)\b", sql, re.IGNORECASE) else "1",
            "localParams": [],
            "udfs": "",
            "connParams": "",
            "displayRows": 10,
        }
        return {
            "name": name,
            "version": 1,
            "description": f"dwlle node {node.id}",
            "delayTime": 0,
            "taskType": "SQL",
            "taskParams": json.dumps(task_params, ensure_ascii=False, separators=(",", ":")),
            "flag": "YES",
            "taskPriority": "MEDIUM",
            "workerGroup": "default",
            "failRetryTimes": 0,
            "failRetryInterval": 1,
            "timeoutFlag": "OPEN" if timeout_seconds is not None else "CLOSE",
            "timeoutNotifyStrategy": "FAILED" if timeout_seconds is not None else "",
            "timeout": timeout_seconds // 60 if timeout_seconds is not None else 0,
            "environmentCode": -1,
        }

    def _quality_sql(
        self,
        node: WorkflowNode,
        quality_table_resolver: QualityTableResolver | None,
    ) -> str:
        rule = node.config.get("rule")
        if rule != "not_null":
            raise WorkflowCompileError("quality_check only supports the not_null rule")
        dataset_value = node.config.get("dataset_asset_id")
        if (
            isinstance(dataset_value, bool)
            or not isinstance(dataset_value, int)
            or dataset_value <= 0
        ):
            raise WorkflowCompileError(
                "quality_check.config.dataset_asset_id must be a positive integer"
            )
        column = self._required_string(node.config.get("column"), "quality_check.config.column")
        if not _IDENTIFIER.fullmatch(column):
            raise WorkflowCompileError(
                "quality_check.config.column must be a simple SQL identifier"
            )
        table_value = node.config.get("table")
        if table_value is None and quality_table_resolver is not None:
            table_value = quality_table_resolver(dataset_value)
        table = self._required_string(table_value, "quality_check table binding")
        parts = table.split(".")
        if not 1 <= len(parts) <= 3 or any(not _IDENTIFIER.fullmatch(part) for part in parts):
            raise WorkflowCompileError(
                "quality_check table binding must be a qualified SQL identifier"
            )
        return (
            "SELECT CASE WHEN COUNT(*) FILTER "
            f'(WHERE "{column}" IS NULL) = 0 THEN 1 '
            "ELSE CAST('not_null quality check failed' AS INTEGER) END "
            f"FROM {table}"
        )

    @staticmethod
    def _required_string(value: object, field: str) -> str:
        if not isinstance(value, str) or not value.strip():
            raise WorkflowCompileError(f"{field} must be a non-empty string")
        return value.strip()


def get_dolphinscheduler_compiler() -> DolphinSchedulerCompiler:
    return DolphinSchedulerCompiler(datasource_id=settings.ds_trino_datasource_id)
