from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class KubernetesMetrics:
    cpu_percent: float
    memory_percent: float


class KubernetesMetricsProvider(Protocol):
    def get_environment_metrics(self, namespace: str) -> KubernetesMetrics: ...


class KubernetesMetricsError(Exception):
    http_status = 502

    def __init__(self, public_message: str) -> None:
        super().__init__(public_message)
        self.public_message = public_message


class KubernetesMetricsConfigurationError(KubernetesMetricsError):
    http_status = 503


class KubernetesMetricsUnavailableError(KubernetesMetricsError):
    http_status = 503


class KubernetesMetricsResponseError(KubernetesMetricsError):
    http_status = 502
