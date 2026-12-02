import json

import pytest

from app.clients.kubernetes_metrics import HTTPKubernetesMetricsProvider


class FakeResponse:
    def __init__(self, payload: object) -> None:
        self.payload = payload

    def read(self, _limit: int = -1) -> bytes:
        return json.dumps(self.payload).encode()

    def __enter__(self) -> "FakeResponse":
        return self

    def __exit__(self, *_args: object) -> None:
        return None


def test_reads_standard_pod_metrics_and_computes_limits(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    payload = {
        "items": [
            {
                "containers": [
                    {
                        "usage": {"cpu": "10216339n", "memory": "789Mi"},
                        "resources": {
                            "requests": {"cpu": "500m", "memory": "1536Mi"},
                            "limits": {"cpu": "2", "memory": "2560Mi"},
                        },
                    }
                ]
            }
        ]
    }
    spec = {
        "items": [
            {
                "spec": {
                    "containers": [
                        {
                            "name": "dolphinscheduler",
                            "resources": {
                                "requests": {"cpu": "500m", "memory": "1536Mi"},
                                "limits": {"cpu": "2", "memory": "2560Mi"},
                            },
                        }
                    ]
                }
            }
        ]
    }

    def fake_urlopen(request: object, **_kwargs: object) -> FakeResponse:
        url = getattr(request, "full_url", "")
        return FakeResponse(spec if "/api/v1/" in url else payload)

    monkeypatch.setattr("app.clients.kubernetes_metrics.urlopen", fake_urlopen)
    provider = HTTPKubernetesMetricsProvider(
        url_template="https://127.0.0.1:10443/apis/metrics.k8s.io/v1beta1/namespaces/{namespace}/pods",
        verify_tls=False,
        pods_url_template="https://127.0.0.1:10443/api/v1/namespaces/{namespace}/pods",
    )

    metrics = provider.get_environment_metrics("dwlle")

    assert metrics.cpu_percent == pytest.approx(0.010216339 / 2 * 100)
    assert metrics.memory_percent == pytest.approx(789 / 2560 * 100)


def test_reads_legacy_percentage_response(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "app.clients.kubernetes_metrics.urlopen",
        lambda *_args, **_kwargs: FakeResponse({"cpu_percent": 42.5, "memory_percent": 63.0}),
    )
    provider = HTTPKubernetesMetricsProvider(url_template="http://metrics.local/{namespace}")

    metrics = provider.get_environment_metrics("dwlle")

    assert metrics.cpu_percent == 42.5
    assert metrics.memory_percent == 63.0
