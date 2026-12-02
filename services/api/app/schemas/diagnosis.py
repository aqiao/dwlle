from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class RootCauseCandidate(BaseModel):
    cause: str = Field(min_length=1, max_length=500)
    evidence_references: list[str] = Field(min_length=1, max_length=10)


class ModelDiagnosis(BaseModel):
    summary: str = Field(min_length=1, max_length=1000)
    root_cause_candidates: list[RootCauseCandidate] = Field(min_length=1, max_length=3)
    suggestions: list[str] = Field(min_length=1, max_length=5)


class DiagnosisFeedbackRead(BaseModel):
    helpful: bool
    updated_at: datetime


class DiagnosisFeedbackUpdate(BaseModel):
    helpful: bool


class DiagnosisRead(BaseModel):
    summary: str
    category: Literal["execution_error"]
    evidence: list[str]
    root_cause_candidates: list[RootCauseCandidate] = Field(max_length=3)
    suggestions: list[str]
    source: Literal["rule", "model"]
    model_provider: str | None = None
    evidence_references: list[str] = Field(default_factory=list)
    feedback: DiagnosisFeedbackRead | None = None
