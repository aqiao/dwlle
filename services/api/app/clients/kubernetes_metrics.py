import json
import math
import re
import ssl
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
        verify_tls: bool = True,
        pods_url_template: str = "",
    ) -> None:
        self.url_template = url_template
        self.pods_url_template = pods_url_template
        self.token = token
        self.timeout_seconds = timeout_seconds
        self._ssl_context = None if verify_tls else ssl._create_unverified_context()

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
            if self._ssl_context is None:
                response_context = urlopen(request, timeout=self.timeout_seconds)
            else:
                response_context = urlopen(
                    request, timeout=self.timeout_seconds, context=self._ssl_context
                )
            with response_context as response:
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
        if isinstance(data.get("items"), list):
            pod_specs = self._pod_specs(namespace) if self.pods_url_template else []
            return self._pod_metrics(cast(list[object], data["items"]), pod_specs)
        return KubernetesMetrics(
            cpu_percent=self._percent(data.get("cpu_percent"), "cpu_percent"),
            memory_percent=self._percent(data.get("memory_percent"), "memory_percent"),
        )

    def _pod_specs(self, namespace: str) -> list[object]:
        url = self.pods_url_template.format(namespace=quote(namespace, safe=""))
        headers = {"Accept": "application/json"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        request = Request(url, headers=headers, method="GET")
        try:
            if self._ssl_context is None:
                response_context = urlopen(request, timeout=self.timeout_seconds)
            else:
                response_context = urlopen(
                    request, timeout=self.timeout_seconds, context=self._ssl_context
                )
            with response_context as response:
                raw = response.read(2_000_001)
        except HTTPError as error:
            raise KubernetesMetricsResponseError(
                f"Kubernetes pod spec request failed with HTTP {error.code}"
            ) from error
        except TimeoutError as error:
            raise KubernetesMetricsUnavailableError("Kubernetes pod specs timed out") from error
        except URLError as error:
            raise KubernetesMetricsUnavailableError(
                "Kubernetes pod specs are unavailable"
            ) from error
        if len(raw) > 2_000_000:
            raise KubernetesMetricsResponseError("Kubernetes pod specs are too large")
        try:
            payload = json.loads(raw)
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise KubernetesMetricsResponseError("Kubernetes pod specs are invalid") from error
        if not isinstance(payload, dict) or not isinstance(payload.get("items"), list):
            raise KubernetesMetricsResponseError("Kubernetes pod specs are invalid")
        return cast(list[object], payload["items"])

    @classmethod
    def _pod_metrics(cls, items: list[object], specs: list[object]) -> KubernetesMetrics:
        resource_by_container: dict[str, dict[str, object]] = {}
        for spec in specs:
            if not isinstance(spec, dict):
                continue
            metadata = spec.get("metadata")
            pod_spec = spec.get("spec")
            if not isinstance(metadata, dict) or not isinstance(pod_spec, dict):
                continue
            for container in pod_spec.get("containers", []):
                if isinstance(container, dict) and isinstance(container.get("name"), str):
                    resources = container.get("resources")
                    if isinstance(resources, dict):
                        resource_by_container[container["name"]] = resources
        cpu_usage = 0.0
        memory_usage = 0
        cpu_limit = 0.0
        memory_limit = 0
        for item in items:
            if not isinstance(item, dict):
                raise KubernetesMetricsResponseError("Kubernetes pod metrics are invalid")
            containers = item.get("containers")
            if not isinstance(containers, list):
                raise KubernetesMetricsResponseError("Kubernetes pod containers are invalid")
            for container in containers:
                if not isinstance(container, dict):
                    raise KubernetesMetricsResponseError("Kubernetes container metrics are invalid")
                usage = container.get("usage")
                if not isinstance(usage, dict):
                    raise KubernetesMetricsResponseError("Kubernetes resource usage is invalid")
                cpu_usage += cls._cpu_cores(usage.get("cpu"))
                memory_usage += cls._memory_bytes(usage.get("memory"))
                resources = container.get("resources")
                if not isinstance(resources, dict):
                    name = container.get("name")
                    resources = resource_by_container.get(name if isinstance(name, str) else "", {})
                limits = resources.get("limits")
                requests = resources.get("requests")
                limits_or_requests = limits if isinstance(limits, dict) else requests
                if not isinstance(limits_or_requests, dict):
                    continue
                cpu_limit += cls._cpu_cores(limits_or_requests.get("cpu"))
                memory_limit += cls._memory_bytes(limits_or_requests.get("memory"))
        if cpu_limit <= 0 or memory_limit <= 0:
            raise KubernetesMetricsResponseError("Kubernetes resource limits are missing")
        return KubernetesMetrics(
            cpu_percent=cpu_usage / cpu_limit * 100,
            memory_percent=memory_usage / memory_limit * 100,
        )

    @staticmethod
    def _cpu_cores(value: object) -> float:
        if isinstance(value, bool) or not isinstance(value, (int, float, str)):
            raise KubernetesMetricsResponseError("Kubernetes CPU quantity is invalid")
        if isinstance(value, (int, float)):
            return float(value)
        match = re.fullmatch(r"(\d+(?:\.\d+)?)([num]?)", value)
        if match is None:
            raise KubernetesMetricsResponseError("Kubernetes CPU quantity is invalid")
        cores = float(match.group(1))
        multiplier = {"n": 1e-9, "u": 1e-6, "m": 1e-3, "": 1.0}
        return cores * multiplier[match.group(2)]

    @staticmethod
    def _memory_bytes(value: object) -> int:
        if isinstance(value, bool) or not isinstance(value, (int, float, str)):
            raise KubernetesMetricsResponseError("Kubernetes memory quantity is invalid")
        if isinstance(value, (int, float)):
            return int(value)
        match = re.fullmatch(r"(\d+)(Ki|Mi|Gi|Ti)?", value)
        if match is None:
            raise KubernetesMetricsResponseError("Kubernetes memory quantity is invalid")
        amount = int(match.group(1))
        multiplier = {"Ki": 1024, "Mi": 1024**2, "Gi": 1024**3, "Ti": 1024**4}
        return amount * multiplier.get(match.group(2) or "", 1)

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
        verify_tls=settings.kubernetes_metrics_verify_tls,
        pods_url_template=settings.kubernetes_pods_url,
    )
