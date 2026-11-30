import json
import math
from typing import cast
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlsplit
from urllib.request import Request, urlopen

from app.config import settings
from app.services.kubernetes_metrics import (
    KubernetesMetrics,
    KubernetesMetricsConfigurationError,
    KubernetesMetricsProvider,
    KubernetesMetricsResponseError,
    KubernetesMetricsUnavailableError,
)


class HTTPKubernetesMetricsProvider:
    def __init__(
        self,
        *,
        url_template: str,
        token: str = "",
        timeout_seconds: float = 5.0,
    ) -> None:
        self.url_template = url_template
        self.token = token
        self.timeout_seconds = timeout_seconds

    def get_environment_metrics(self, namespace: str) -> KubernetesMetrics:
        if not self.url_template:
            raise KubernetesMetricsConfigurationError(
                "Kubernetes metrics URL must be configured"
            )
        if self.timeout_seconds <= 0:
            raise KubernetesMetricsConfigurationError(
                "Kubernetes metrics timeout must be greater than zero"
            )
        try:
            url = self.url_template.format(namespace=quote(namespace, safe=""))
        except (KeyError, ValueError) as error:
            raise KubernetesMetricsConfigurationError(
                "Kubernetes metrics URL template is invalid"
            ) from error
        parsed = urlsplit(url)
        if (
            parsed.scheme not in ("http", "https")
            or not parsed.netloc
            or parsed.username is not None
            or parsed.password is not None
        ):
            raise KubernetesMetricsConfigurationError(
                "Kubernetes metrics URL must be an HTTP(S) URL without embedded credentials"
            )
        headers = {"Accept": "application/json"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        request = Request(url, headers=headers, method="GET")
        try:
            with urlopen(request, timeout=self.timeout_seconds) as response:
                raw = response.read(1_000_001)
        except HTTPError as error:
            raise KubernetesMetricsResponseError(
                f"Kubernetes metrics request failed with HTTP {error.code}"
            ) from error
        except TimeoutError as error:
            raise KubernetesMetricsUnavailableError(
                "Kubernetes metrics request timed out"
            ) from error
        except URLError as error:
            raise KubernetesMetricsUnavailableError("Kubernetes metrics are unavailable") from error
        if len(raw) > 1_000_000:
            raise KubernetesMetricsResponseError("Kubernetes metrics response is too large")
        try:
            payload = json.loads(raw)
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise KubernetesMetricsResponseError(
                "Kubernetes metrics returned an invalid JSON response"
            ) from error
        if not isinstance(payload, dict):
            raise KubernetesMetricsResponseError(
                "Kubernetes metrics response structure is invalid"
            )
        data = cast(dict[str, object], payload)
        return KubernetesMetrics(
            cpu_percent=self._percent(data.get("cpu_percent"), "cpu_percent"),
            memory_percent=self._percent(data.get("memory_percent"), "memory_percent"),
        )

    @staticmethod
    def _percent(value: object, field: str) -> float:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise KubernetesMetricsResponseError(
                f"Kubernetes metrics field {field} is missing or invalid"
            )
        result = float(value)
        if not math.isfinite(result) or not 0 <= result <= 100:
            raise KubernetesMetricsResponseError(
                f"Kubernetes metrics field {field} must be between 0 and 100"
            )
        return result


def get_kubernetes_metrics_provider() -> KubernetesMetricsProvider:
    return HTTPKubernetesMetricsProvider(
        url_template=settings.kubernetes_metrics_url,
        token=settings.kubernetes_metrics_token,
        timeout_seconds=settings.kubernetes_metrics_timeout_seconds,
    )
