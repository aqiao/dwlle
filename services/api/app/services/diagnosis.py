from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from app.schemas.diagnosis import DiagnosisRead
from app.services.redaction import redact_evidence
from app.services.run import RunService


class DiagnosisService:
    def __init__(self, db: Session) -> None:
        self.db = db

    def diagnose(self, tenant_id: str, run_id: int) -> DiagnosisRead:
        run = RunService(self.db).get(tenant_id, run_id)
        if run.status != "failed":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Diagnosis is available only for failed runs",
            )
        raw_evidence = run.error_summary or (
            f"DS workflow instance {run.external_run_id or 'unknown'} failed"
        )
        evidence = redact_evidence(raw_evidence) or "DS execution failed without an error summary"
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
            suggestions=["检查 SQL、DataAssetBinding 和数据平面连接"],
            source="rule",
        )
