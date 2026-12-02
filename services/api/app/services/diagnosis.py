import json
from datetime import datetime

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.clients.dolphinscheduler import DolphinSchedulerGateway
from app.models.diagnosis import DiagnosisFeedback
from app.models.run import Run
from app.models.workflow import WorkflowVersion
from app.schemas.diagnosis import (
    DiagnosisFeedbackRead,
    DiagnosisRead,
    ModelDiagnosis,
    RootCauseCandidate,
)
from app.services.model import (
    DiagnosisContext,
    ModelProvider,
    ModelProviderError,
    ModelResponseError,
)
from app.services.redaction import redact_evidence, redact_mapping, redact_text
from app.services.run import RunService


class DiagnosisService:
    def __init__(
        self,
        db: Session,
        ds_client: DolphinSchedulerGateway | None = None,
        model_provider: ModelProvider | None = None,
    ) -> None:
        self.db = db
        self.ds_client = ds_client
        self.model_provider = model_provider

    def diagnose(self, tenant_id: str, run_id: int, user_id: int) -> DiagnosisRead:
        run = RunService(self.db).get(tenant_id, run_id)
        self._require_failed(run)
        context = self._collect_context(run)
        feedback = self._get_feedback(tenant_id, run.id, user_id)
        fallback = self._rule_diagnosis(run, context, feedback)
        if self.model_provider is None:
            return fallback
        try:
            analysis = self.model_provider.diagnose(context)
            return self._model_diagnosis(analysis, context, feedback)
        except ModelProviderError:
            return fallback

    def set_feedback(
        self, tenant_id: str, run_id: int, user_id: int, helpful: bool
    ) -> DiagnosisFeedbackRead:
        run = RunService(self.db).get(tenant_id, run_id)
        self._require_failed(run)
        feedback = self.db.scalar(
            select(DiagnosisFeedback).where(
                DiagnosisFeedback.tenant_id == tenant_id,
                DiagnosisFeedback.run_id == run.id,
                DiagnosisFeedback.user_id == user_id,
            )
        )
        if feedback is None:
            feedback = DiagnosisFeedback(
                tenant_id=tenant_id,
                workspace_id=run.workspace_id,
                run_id=run.id,
                user_id=user_id,
                helpful=helpful,
            )
            self.db.add(feedback)
        else:
            feedback.helpful = helpful
        self.db.commit()
        self.db.refresh(feedback)
        return self._feedback_read(feedback)

    def _collect_context(self, run: Run) -> DiagnosisContext:
        error_reference = f"run:{run.id}:error_summary"
        error_evidence = redact_evidence(run.error_summary) or (
            f"DS workflow instance {run.external_run_id or 'unknown'} failed"
        )
        evidence = {error_reference: error_evidence}
        run_metadata = {
            "id": run.id,
            "status": run.status,
            "trigger_type": run.trigger_type,
            "attempt": run.attempt,
            "created_at": self._timestamp(run.created_at),
            "started_at": self._timestamp(run.started_at),
            "finished_at": self._timestamp(run.finished_at),
            "error_summary": error_evidence,
            "error_reference": error_reference,
        }

        logs: list[dict[str, object]] = []
        try:
            log_result = RunService(self.db, self.ds_client).logs(run.tenant_id, run.id, 20)
        except HTTPException:
            log_result = None
        if log_result is not None:
            for entry in log_result.entries:
                reference = f"run:{run.id}:task:{entry.task_instance_id}"
                message = redact_text(entry.message, 2000)
                entry_evidence = redact_text(
                    f"{entry.task_name} ({entry.state}): {message or 'no log message'}", 2200
                )
                evidence[reference] = entry_evidence
                logs.append(
                    {
                        "evidence_reference": reference,
                        "task_instance_id": entry.task_instance_id,
                        "task_name": entry.task_name,
                        "state": entry.state,
                        "started_at": self._timestamp(entry.started_at),
                        "finished_at": self._timestamp(entry.finished_at),
                        "message": message,
                    }
                )

        recent_runs = list(
            self.db.scalars(
                select(Run)
                .where(
                    Run.tenant_id == run.tenant_id,
                    Run.workspace_id == run.workspace_id,
                    Run.workflow_id == run.workflow_id,
                    Run.id != run.id,
                )
                .order_by(Run.created_at.desc(), Run.id.desc())
                .limit(5)
            ).all()
        )
        recent_run_metadata: list[dict[str, object]] = []
        for recent in recent_runs:
            reference = f"recent_run:{recent.id}"
            recent_error = redact_evidence(recent.error_summary)
            recent_evidence = redact_text(
                f"Run {recent.id} status={recent.status} attempt={recent.attempt} {recent_error}",
                800,
            )
            evidence[reference] = recent_evidence
            recent_run_metadata.append(
                {
                    "evidence_reference": reference,
                    "id": recent.id,
                    "status": recent.status,
                    "trigger_type": recent.trigger_type,
                    "attempt": recent.attempt,
                    "created_at": self._timestamp(recent.created_at),
                    "started_at": self._timestamp(recent.started_at),
                    "finished_at": self._timestamp(recent.finished_at),
                    "error_summary": recent_error,
                }
            )

        version = self.db.get(WorkflowVersion, run.workflow_version_id)
        if version is None or version.workflow_id != run.workflow_id:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Run has no published workflow version",
            )
        previous = self.db.scalar(
            select(WorkflowVersion)
            .where(
                WorkflowVersion.workflow_id == run.workflow_id,
                WorkflowVersion.version < version.version,
            )
            .order_by(WorkflowVersion.version.desc())
            .limit(1)
        )
        version_reference = f"workflow_version:{version.id}"
        redacted_definition = redact_mapping(version.definition)
        definition_text = json.dumps(redacted_definition, ensure_ascii=False)[:2000]
        evidence[version_reference] = redact_text(
            f"Workflow version {version.version}: {definition_text}", 2200
        )
        workflow_version = redact_mapping(
            {
                "evidence_reference": version_reference,
                "id": version.id,
                "version": version.version,
                "status": version.status,
                "published_at": self._timestamp(version.published_at),
                "definition": redacted_definition,
            }
        )

        change_reference = f"workflow_change:{run.workflow_id}:{version.version}"
        recent_change = redact_mapping(
            {
                "evidence_reference": change_reference,
                "from_version": previous.version if previous is not None else None,
                "to_version": version.version,
                "changed_nodes": self._changed_nodes(version.definition, previous),
                "edges_changed": (
                    previous is not None
                    and version.definition.get("edges") != previous.definition.get("edges")
                ),
                "initial_version": previous is None,
            }
        )
        evidence[change_reference] = redact_text(
            "Recent workflow change: "
            + json.dumps(recent_change, ensure_ascii=False, separators=(",", ":")),
            1200,
        )
        return DiagnosisContext(
            run=redact_mapping(run_metadata),
            logs=logs,
            recent_runs=recent_run_metadata,
            workflow_version=workflow_version,
            recent_change=recent_change,
            evidence=evidence,
        )

    def _rule_diagnosis(
        self,
        run: Run,
        context: DiagnosisContext,
        feedback: DiagnosisFeedbackRead | None,
    ) -> DiagnosisRead:
        reference = f"run:{run.id}:error_summary"
        evidence = context.evidence[reference]
        lowered = evidence.lower()
        if "timeout" in lowered or "timed out" in lowered:
            summary = "DS 执行失败：执行超时"
        elif "sql" in lowered or "syntax" in lowered or "trino" in lowered:
            summary = "DS 执行失败：SQL 错误"
        elif "connect" in lowered or "jdbc" in lowered or "refused" in lowered:
            summary = "DS 执行失败：数据平面连接错误"
        else:
            summary = "DS 执行失败：连接或 SQL 错误"
        return DiagnosisRead(
            summary=summary,
            category="execution_error",
            evidence=[evidence],
            root_cause_candidates=[
                RootCauseCandidate(cause=summary, evidence_references=[reference])
            ],
            suggestions=["检查 SQL、DataAssetBinding 和数据平面连接"],
            source="rule",
            model_provider=None,
            evidence_references=[reference],
            feedback=feedback,
        )

    def _model_diagnosis(
        self,
        analysis: ModelDiagnosis,
        context: DiagnosisContext,
        feedback: DiagnosisFeedbackRead | None,
    ) -> DiagnosisRead:
        references: list[str] = []
        candidates: list[RootCauseCandidate] = []
        for candidate in analysis.root_cause_candidates:
            if any(
                reference not in context.evidence
                for reference in candidate.evidence_references
            ):
                raise ModelResponseError("Model diagnosis references unknown evidence")
            cause = redact_text(candidate.cause, 500)
            if not cause:
                raise ModelResponseError("Model diagnosis contains an empty root cause")
            candidates.append(
                RootCauseCandidate(
                    cause=cause, evidence_references=candidate.evidence_references
                )
            )
            for reference in candidate.evidence_references:
                if reference not in references:
                    references.append(reference)
        if not references:
            raise ModelResponseError("Model diagnosis has no evidence references")
        summary = redact_text(analysis.summary, 1000)
        suggestions = [redact_text(item, 500) for item in analysis.suggestions]
        if not summary or any(not item for item in suggestions):
            raise ModelResponseError("Model diagnosis contains an empty response field")
        return DiagnosisRead(
            summary=summary,
            category="execution_error",
            evidence=[context.evidence[reference] for reference in references],
            root_cause_candidates=candidates,
            suggestions=suggestions,
            source="model",
            model_provider=self.model_provider.name if self.model_provider is not None else None,
            evidence_references=references,
            feedback=feedback,
        )

    def _get_feedback(
        self, tenant_id: str, run_id: int, user_id: int
    ) -> DiagnosisFeedbackRead | None:
        feedback = self.db.scalar(
            select(DiagnosisFeedback).where(
                DiagnosisFeedback.tenant_id == tenant_id,
                DiagnosisFeedback.run_id == run_id,
                DiagnosisFeedback.user_id == user_id,
            )
        )
        return self._feedback_read(feedback) if feedback is not None else None

    @staticmethod
    def _feedback_read(feedback: DiagnosisFeedback) -> DiagnosisFeedbackRead:
        return DiagnosisFeedbackRead(helpful=feedback.helpful, updated_at=feedback.updated_at)

    @staticmethod
    def _require_failed(run: Run) -> None:
        if run.status != "failed":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Diagnosis is available only for failed runs",
            )

    @staticmethod
    def _timestamp(value: datetime | None) -> str | None:
        return value.isoformat() if value is not None else None

    @staticmethod
    def _changed_nodes(
        definition: dict[str, object], previous: WorkflowVersion | None
    ) -> list[str]:
        current_nodes = DiagnosisService._nodes_by_id(definition)
        previous_nodes = DiagnosisService._nodes_by_id(previous.definition) if previous else {}
        return sorted(
            redact_text(node_id, 80)
            for node_id in current_nodes.keys() | previous_nodes.keys()
            if current_nodes.get(node_id) != previous_nodes.get(node_id)
        )[:50]

    @staticmethod
    def _nodes_by_id(definition: dict[str, object]) -> dict[str, object]:
        nodes = definition.get("nodes")
        if not isinstance(nodes, list):
            return {}
        return {
            node["id"]: node
            for node in nodes
            if isinstance(node, dict) and isinstance(node.get("id"), str)
        }
