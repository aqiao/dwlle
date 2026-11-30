import json
from dataclasses import dataclass
from typing import Protocol

from app.schemas.diagnosis import ModelDiagnosis


class ModelProviderError(Exception):
    pass


class ModelUnavailableError(ModelProviderError):
    pass


class ModelResponseError(ModelProviderError):
    pass


@dataclass(frozen=True)
class DiagnosisContext:
    run: dict[str, object]
    logs: list[dict[str, object]]
    recent_runs: list[dict[str, object]]
    workflow_version: dict[str, object]
    recent_change: dict[str, object]
    evidence: dict[str, str]

    def to_json(self) -> str:
        return json.dumps(
            {
                "run": self.run,
                "logs": self.logs,
                "recent_runs": self.recent_runs,
                "workflow_version": self.workflow_version,
                "recent_change": self.recent_change,
            },
            ensure_ascii=False,
            separators=(",", ":"),
        )[:60000]


class ModelProvider(Protocol):
    @property
    def name(self) -> str: ...

    def diagnose(self, context: DiagnosisContext) -> ModelDiagnosis: ...


@dataclass(frozen=True)
class UnavailableModelProvider:
    name: str

    def diagnose(self, context: DiagnosisContext) -> ModelDiagnosis:
        raise ModelUnavailableError(f"Model provider {self.name} is not supported")
