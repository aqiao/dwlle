import re

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.clients.dolphinscheduler import DolphinSchedulerError, DolphinSchedulerGateway
from app.models.scenario import Scenario
from app.models.workflow import Workflow, WorkflowVersion
from app.models.workspace import Workspace
from app.schemas.workflow import WorkflowCreate, WorkflowDefinition, WorkflowTemplateCreate
from app.services.components import ComponentValidationError, validate_component_node
from app.services.dolphinscheduler_compiler import (
    DolphinSchedulerCompiler,
    QualityTableResolver,
    WorkflowCompileError,
)


class WorkflowService:
    def __init__(
        self,
        db: Session,
        ds_client: DolphinSchedulerGateway | None = None,
        compiler: DolphinSchedulerCompiler | None = None,
    ) -> None:
        self.db = db
        self.ds_client = ds_client
        self.compiler = compiler

    def create(self, tenant_id: str, payload: WorkflowCreate) -> Workflow:
        workspace = self.db.get(Workspace, payload.workspace_id)
        if workspace is None or workspace.tenant_id != tenant_id:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workspace not found")
        if payload.scenario_id is not None:
            scenario = self.db.get(Scenario, payload.scenario_id)
            if (
                scenario is None
                or scenario.tenant_id != tenant_id
                or scenario.workspace_id != payload.workspace_id
            ):
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND, detail="Scenario not found"
                )
        existing = self.db.scalar(
            select(Workflow).where(
                Workflow.tenant_id == tenant_id,
                Workflow.workspace_id == payload.workspace_id,
                Workflow.workflow_key == payload.workflow_key,
            )
        )
        if existing is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT, detail="Workflow key already exists"
            )

        workflow = Workflow(
            tenant_id=tenant_id,
            workspace_id=payload.workspace_id,
            scenario_id=payload.scenario_id,
            workflow_key=payload.workflow_key,
            name=payload.name,
            description=payload.description,
            schedule=payload.schedule,
            owner=payload.owner,
            environment=payload.environment,
        )
        self.db.add(workflow)
        self.db.commit()
        self.db.refresh(workflow)
        return workflow

    def create_from_trino_ctas_quality_template(
        self, tenant_id: str, payload: WorkflowTemplateCreate
    ) -> tuple[Workflow, WorkflowDefinition]:
        source_table = self._template_table(payload.source_table, "source_table")
        target_table = self._template_table(payload.target_table, "target_table")
        if source_table == target_table:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Template source_table and target_table must differ",
            )
        definition = WorkflowDefinition.model_validate(
            {
                "nodes": [
                    {
                        "id": "ctas",
                        "type": "trino_sql",
                        "name": "Trino CTAS",
                        "config": {
                            "sql": f"CREATE TABLE {target_table} AS SELECT * FROM {source_table}",
                            "output_asset_id": payload.dataset_asset_id,
                        },
                        "outputs": [payload.dataset_asset_id],
                    },
                    {
                        "id": "quality",
                        "type": "quality_check",
                        "name": "Quality check",
                        "config": {
                            "rule": "not_null",
                            "dataset_asset_id": payload.dataset_asset_id,
                            "column": payload.column,
                        },
                        "inputs": [payload.dataset_asset_id],
                    },
                ],
                "edges": [{"source": "ctas", "target": "quality"}],
            }
        )
        self._validate_definition(definition)
        workflow = self.create(tenant_id, payload)
        return workflow, definition

    @staticmethod
    def _template_table(value: str, field: str) -> str:
        parts = value.split(".")
        if not 1 <= len(parts) <= 3 or any(
            not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", part) for part in parts
        ):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"Template {field} must be a qualified SQL identifier",
            )
        return ".".join(f'"{part}"' for part in parts)

    def list_workflows(self, tenant_id: str, workspace_id: int) -> list[Workflow]:
        return list(
            self.db.scalars(
                select(Workflow)
                .where(Workflow.tenant_id == tenant_id, Workflow.workspace_id == workspace_id)
                .order_by(Workflow.name)
            ).all()
        )

    def get(self, tenant_id: str, workflow_id: int) -> Workflow:
        workflow = self.db.get(Workflow, workflow_id)
        if workflow is None or workflow.tenant_id != tenant_id:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workflow not found")
        return workflow

    def publish(
        self,
        tenant_id: str,
        workflow_id: int,
        definition: WorkflowDefinition,
        quality_table_resolver: QualityTableResolver | None = None,
    ) -> WorkflowVersion:
        workflow = self.get(tenant_id, workflow_id)
        self._validate_definition(definition)
        if self.ds_client is None or self.compiler is None:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="DolphinScheduler publishing is not configured",
            )
        version_number = workflow.current_version + 1
        try:
            compiled = self.compiler.compile(
                workflow_id=workflow.id,
                version=version_number,
                definition=definition,
                quality_table_resolver=quality_table_resolver,
            )
            external_workflow_code = self.ds_client.create_workflow(compiled)
        except WorkflowCompileError as error:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(error)
            ) from error
        except DolphinSchedulerError as error:
            raise HTTPException(
                status_code=error.http_status, detail=error.public_message
            ) from error
        version = WorkflowVersion(
            workflow_id=workflow.id,
            version=version_number,
            definition=definition.model_dump(),
            external_workflow_code=external_workflow_code,
            status="published",
        )
        workflow.current_version = version_number
        workflow.status = "published"
        self.db.add(version)
        self.db.commit()
        self.db.refresh(version)
        return version

    def set_schedule(self, tenant_id: str, workflow_id: int, schedule: str) -> Workflow:
        workflow = self.get(tenant_id, workflow_id)
        version = self.db.scalar(
            select(WorkflowVersion).where(
                WorkflowVersion.workflow_id == workflow_id,
                WorkflowVersion.version == workflow.current_version,
            )
        )
        if version is None or version.external_workflow_code is None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Published workflow version has no DolphinScheduler mapping",
            )
        if self.ds_client is None:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="DolphinScheduler scheduling is not configured",
            )
        try:
            self.ds_client.set_workflow_schedule(version.external_workflow_code, schedule)
        except DolphinSchedulerError as error:
            raise HTTPException(
                status_code=error.http_status, detail=error.public_message
            ) from error
        workflow.schedule = schedule
        self.db.commit()
        self.db.refresh(workflow)
        return workflow

    def rollback(
        self,
        tenant_id: str,
        workflow_id: int,
        target_version: int,
        quality_table_resolver: QualityTableResolver | None = None,
    ) -> WorkflowVersion:
        self.get(tenant_id, workflow_id)
        historical = self.db.scalar(
            select(WorkflowVersion).where(
                WorkflowVersion.workflow_id == workflow_id,
                WorkflowVersion.version == target_version,
            )
        )
        if historical is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Workflow version not found"
            )
        definition = WorkflowDefinition.model_validate(historical.definition)
        return self.publish(
            tenant_id,
            workflow_id,
            definition,
            quality_table_resolver=quality_table_resolver,
        )

    def list_versions(self, tenant_id: str, workflow_id: int) -> list[WorkflowVersion]:
        self.get(tenant_id, workflow_id)
        return list(
            self.db.scalars(
                select(WorkflowVersion)
                .where(WorkflowVersion.workflow_id == workflow_id)
                .order_by(WorkflowVersion.version.desc())
            ).all()
        )

    @staticmethod
    def _validate_definition(definition: WorkflowDefinition) -> None:
        for node in definition.nodes:
            try:
                validate_component_node(node)
            except ComponentValidationError as error:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(error)
                ) from error

        node_ids = [node.id for node in definition.nodes]
        if len(node_ids) != len(set(node_ids)):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="Node IDs must be unique"
            )
        known_ids = set(node_ids)
        for edge in definition.edges:
            if edge.source not in known_ids or edge.target not in known_ids:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail="Edge references an unknown node",
                )
            if edge.source == edge.target:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail="Self-loop is not allowed",
                )

        adjacency: dict[str, list[str]] = {node_id: [] for node_id in node_ids}
        for edge in definition.edges:
            adjacency[edge.source].append(edge.target)
        visiting: set[str] = set()
        visited: set[str] = set()

        def visit(node_id: str) -> None:
            if node_id in visiting:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail="Workflow contains a cycle",
                )
            if node_id in visited:
                return
            visiting.add(node_id)
            for target in adjacency[node_id]:
                visit(target)
            visiting.remove(node_id)
            visited.add(node_id)

        for node_id in node_ids:
            if node_id not in visited:
                visit(node_id)
