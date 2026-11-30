import json
import urllib.error
import urllib.request
from typing import Self

import pytest

from app.services.trino import (
    TrinoClient,
    TrinoQueryError,
    TrinoTimeoutError,
    TrinoUnavailableError,
)


class FakeResponse:
    def __init__(self, payload: dict[str, object]) -> None:
        self.payload = payload

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *args: object) -> None:
        return None

    def read(self) -> bytes:
        return json.dumps(self.payload).encode("utf-8")


def test_next_uri_pagination_truncates_and_cancels(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    responses = [
        {
            "id": "trino-1",
            "columns": [{"name": "id", "type": "integer"}],
            "data": [[1], [2]],
            "nextUri": "http://trino.test/v1/statement/1",
        },
        {
            "id": "trino-1",
            "columns": [{"name": "id", "type": "integer"}],
            "data": [[3], [4]],
            "nextUri": "http://trino.test/v1/statement/2",
        },
        {},
    ]
    calls: list[tuple[str, str, float]] = []

    def urlopen(request: urllib.request.Request, timeout: float) -> FakeResponse:
        calls.append((request.get_method(), request.full_url, timeout))
        return FakeResponse(responses.pop(0))

    monkeypatch.setattr("app.services.trino.urllib.request.urlopen", urlopen)
    result = TrinoClient("http://trino.test").execute(
        "SELECT id FROM orders",
        max_rows=3,
        timeout_seconds=5,
        workspace_id=1,
        environment="development",
    )

    assert result.query_id == "trino-1"
    assert result.rows == [[1], [2], [3]]
    assert [(column.name, column.type) for column in result.columns] == [("id", "integer")]
    assert [call[0] for call in calls] == ["POST", "GET", "DELETE"]
    assert calls[-1][1] == "http://trino.test/v1/statement/2"


def test_client_reads_trino_scan_statistics(monkeypatch: pytest.MonkeyPatch) -> None:
    def urlopen(_request: urllib.request.Request, timeout: float) -> FakeResponse:
        return FakeResponse(
            {
                "id": "trino-stats",
                "stats": {"physicalInputBytes": 2048, "processedInputBytes": 4096},
            }
        )

    monkeypatch.setattr("app.services.trino.urllib.request.urlopen", urlopen)
    result = TrinoClient("http://trino.test").execute(
        "SELECT 1",
        max_rows=100,
        timeout_seconds=1,
        workspace_id=1,
        environment="development",
    )

    assert result.scan_bytes == 2048


def test_client_enforces_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    def urlopen(_request: urllib.request.Request, timeout: float) -> FakeResponse:
        raise TimeoutError("socket timed out")

    monkeypatch.setattr("app.services.trino.urllib.request.urlopen", urlopen)
    with pytest.raises(TrinoTimeoutError, match="execution timeout"):
        TrinoClient("http://trino.test").execute(
            "SELECT 1",
            max_rows=100,
            timeout_seconds=1,
            workspace_id=1,
            environment="development",
        )


def test_client_does_not_expose_connection_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def urlopen(_request: urllib.request.Request, timeout: float) -> FakeResponse:
        raise urllib.error.URLError("secret-host:8080 refused")

    monkeypatch.setattr("app.services.trino.urllib.request.urlopen", urlopen)
    with pytest.raises(TrinoUnavailableError) as error:
        TrinoClient("http://secret-host:8080").execute(
            "SELECT 1",
            max_rows=100,
            timeout_seconds=1,
            workspace_id=1,
            environment="development",
        )

    assert str(error.value) == "Trino is unavailable"
    assert "secret-host" not in str(error.value)


def test_client_sanitizes_engine_error(monkeypatch: pytest.MonkeyPatch) -> None:
    def urlopen(_request: urllib.request.Request, timeout: float) -> FakeResponse:
        return FakeResponse(
            {
                "id": "trino-error",
                "error": {
                    "errorName": "SYNTAX_ERROR",
                    "errorCode": 65536,
                    "message": "secret-host connection failed",
                    "failureInfo": {"stack": "sensitive stack"},
                },
            }
        )

    monkeypatch.setattr("app.services.trino.urllib.request.urlopen", urlopen)
    with pytest.raises(TrinoQueryError) as error:
        TrinoClient("http://trino.test").execute(
            "SELECT broken",
            max_rows=100,
            timeout_seconds=1,
            workspace_id=1,
            environment="development",
        )

    assert str(error.value) == "Trino query failed: SYNTAX_ERROR (code 65536)"
    assert "secret-host" not in str(error.value)
    assert "stack" not in str(error.value)
