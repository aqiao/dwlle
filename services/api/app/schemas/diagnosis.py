from typing import Literal

from pydantic import BaseModel


class DiagnosisRead(BaseModel):
    summary: str
    category: Literal["execution_error"]
    evidence: list[str]
    suggestions: list[str]
    source: Literal["rule"]
