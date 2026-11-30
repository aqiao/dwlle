import io
import json
from datetime import UTC, datetime
from types import TracebackType
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs
from urllib.request import Request

import pytest

from app.clients.dolphinscheduler import (
    DolphinSchedulerClient,
    DolphinSchedulerConfigurationError,
    DolphinSchedulerResponseError,
    DolphinSchedulerUnavailableError,
    DSWorkflowDefinition,
    DSWorkflowEdge,
    DSWorkflowNode,
)


class FakeResponse:
    def __init__(self, data: object, code: int = 0) -> None:
        self.body = json.dumps({"code": code, "msg": "rejected", "data": data}).encode()

    def __enter__(self) -> "FakeResponse":
        return self

    def __exit__(
        self,
        _type: type[BaseException] | None,
        _value: BaseException | None,
        _traceback: TracebackType | None,
    ) -> None:
        return None

    def read(self, _limit: int = -1) -> bytes:
        return self.body


def install_responses(
    monkeypatch: pytest.MonkeyPatch, responses: list[object]
) -> list[tuple[Request, float]]:
    calls: list[tuple[Request, float]] = []

    def fake_urlopen(request: Request, timeout: float) -> FakeResponse:
        calls.append((request, timeout))
        response = responses.pop(0)
        if isinstance(response, Exception):
            raise response
        assert isinstance(response, FakeResponse)
        return response

    monkeypatch.setattr("app.clients.dolphinscheduler.urlopen", fake_urlopen)
    return calls


def make_client() -> DolphinSchedulerClient:
    return DolphinSchedulerClient(
        base_url="http://ds.test/dolphinscheduler",
        project_code=77,
        token="ds-secret",
        timeout_seconds=2.5,
    )


def make_definition() -> DSWorkflowDefinition:
    return DSWorkflowDefinition(
        name="dwlle-workflow-1-v1",
        description="one-way",
        nodes=[
            DSWorkflowNode("sql", {"name": "sql", "taskParams": "{}"}),
            DSWorkflowNode("quality", {"name": "quality", "taskParams": "{}"}),
        ],
        edges=[DSWorkflowEdge("sql", "quality")],
        timeout=600,
    )


def test_create_workflow_uses_343_contract_auth_and_timeout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = install_responses(
        monkeypatch,
        [FakeResponse([101, 102]), FakeResponse({"code": 9001}), FakeResponse(True)],
    )

    code = make_client().create_workflow(make_definition())

    assert code == 9001
    assert len(calls) == 3
    assert calls[0][0].full_url.endswith("/projects/77/task-definition/gen-task-codes?genNum=2")
    assert calls[1][0].full_url.endswith("/projects/77/workflow-definition")
    assert calls[2][0].full_url.endswith("/projects/77/workflow-definition/9001/release")
    assert all(request.get_header("Token") == "ds-secret" for request, _ in calls)
    assert all(timeout == 2.5 for _, timeout in calls)
    create_form = parse_qs(calls[1][0].data.decode())
    assert create_form["timeout"] == ["600"]
    tasks = json.loads(create_form["taskDefinitionJson"][0])
    relations = json.loads(create_form["taskRelationJson"][0])
    assert [task["code"] for task in tasks] == [101, 102]
    assert [(item["preTaskCode"], item["postTaskCode"]) for item in relations] == [
        (0, 101),
        (101, 102),
    ]
    assert parse_qs(calls[2][0].data.decode())["releaseState"] == ["ONLINE"]


def test_create_schedule_uses_343_contract_and_comes_online(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = install_responses(
        monkeypatch,
        [
            FakeResponse({"totalList": []}),
            FakeResponse({"id": 8}),
            FakeResponse(True),
        ],
    )

    make_client().set_workflow_schedule(9001, "0 0 6 * * ? *")

    assert len(calls) == 3
    assert calls[0][0].full_url.endswith(
        "/projects/77/schedules?pageNo=1&pageSize=100&workflowDefinitionCode=9001"
    )
    assert calls[1][0].get_method() == "POST"
    assert calls[1][0].full_url.endswith("/projects/77/schedules")
    form = parse_qs(calls[1][0].data.decode())
    assert form["workflowDefinitionCode"] == ["9001"]
    schedule = json.loads(form["schedule"][0])
    assert schedule["crontab"] == "0 0 6 * * ? *"
    assert schedule["timezoneId"] == "UTC"
    assert calls[2][0].full_url.endswith("/projects/77/schedules/8/online")


def test_update_schedule_reuses_existing_id(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = install_responses(
        monkeypatch,
        [
            FakeResponse({"totalList": [{"id": 8, "releaseState": "OFFLINE"}]}),
            FakeResponse(True),
            FakeResponse(True),
        ],
    )

    make_client().set_workflow_schedule(9001, "0 0 7 * * ? *")

    assert calls[1][0].get_method() == "PUT"
    assert calls[1][0].full_url.endswith("/projects/77/schedules/8")
    form = parse_qs(calls[1][0].data.decode())
    assert json.loads(form["schedule"][0])["crontab"] == "0 0 7 * * ? *"
    assert calls[2][0].full_url.endswith("/projects/77/schedules/8/online")


def test_manual_takes_only_online_schedule_offline(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = install_responses(
        monkeypatch,
        [FakeResponse({"totalList": [{"id": 8, "releaseState": "ONLINE"}]}), FakeResponse(True)],
    )

    make_client().set_workflow_schedule(9001, "manual")

    assert len(calls) == 2
    assert calls[1][0].get_method() == "PUT"
    assert calls[1][0].full_url.endswith("/projects/77/schedules/8")
    form = parse_qs(calls[1][0].data.decode())
    assert form["releaseState"] == ["OFFLINE"]


def test_start_workflow_uses_instance_api_and_failure_end(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = install_responses(monkeypatch, [FakeResponse([42])])

    run_id = make_client().start_workflow(9001)

    assert run_id == "42"
    request = calls[0][0]
    assert request.full_url.endswith("/projects/77/executors/start-workflow-instance")
    form = parse_qs(request.data.decode())
    assert form["workflowDefinitionCode"] == ["9001"]
    assert form["failureStrategy"] == ["END"]
    assert form["dryRun"] == ["0"]


@pytest.mark.parametrize(
    ("ds_state", "expected"),
    [
        ("SERIAL_WAIT", "queued"),
        ("RUNNING_EXECUTION", "running"),
        ("SUCCESS", "succeeded"),
        ("FAILURE", "failed"),
        ("STOP", "cancelled"),
    ],
)
def test_run_status_mapping(monkeypatch: pytest.MonkeyPatch, ds_state: str, expected: str) -> None:
    install_responses(
        monkeypatch,
        [
            FakeResponse(
                {
                    "id": 42,
                    "workflowDefinitionCode": 9001,
                    "state": ds_state,
                    "startTime": "2026-11-27 10:00:00",
                    "endTime": None,
                }
            ),
            FakeResponse({"totalList": []}),
        ],
    )

    snapshot = make_client().get_workflow_run("42")

    assert snapshot.status == expected
    assert snapshot.external_workflow_code == 9001
    assert snapshot.started_at == datetime(2026, 11, 27, 10, 0, tzinfo=UTC)


def test_get_task_logs_uses_bounded_task_and_log_apis(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = install_responses(
        monkeypatch,
        [
            FakeResponse(
                {
                    "totalList": [
                        {
                            "id": 501,
                            "name": "sql-1",
                            "state": "FAILURE",
                            "startTime": "2026-11-30 10:00:00",
                            "endTime": "2026-11-30 10:01:00",
                        }
                    ]
                }
            ),
            FakeResponse("Trino SQL syntax error"),
        ],
    )

    logs = make_client().get_task_logs("42", limit=1)

    assert len(logs) == 1
    assert logs[0].task_instance_id == 501
    assert logs[0].task_name == "sql-1"
    assert logs[0].message == "Trino SQL syntax error"
    assert len(calls) == 2
    task_url = calls[0][0].full_url
    assert "/projects/77/task-instances?" in task_url
    assert "workflowInstanceId=42" in task_url
    assert "pageSize=1" in task_url
    log_url = calls[1][0].full_url
    assert "/log/detail?" in log_url
    assert "taskInstanceId=501" in log_url
    assert "skipLineNum=0" in log_url
    assert "limit=1000" in log_url
    assert all(request.get_header("Token") == "ds-secret" for request, _ in calls)


def test_http_authentication_error_is_explicit(monkeypatch: pytest.MonkeyPatch) -> None:
    request = Request("http://ds.test/dolphinscheduler")
    install_responses(
        monkeypatch,
        [HTTPError(request.full_url, 401, "unauthorized", {}, io.BytesIO(b"secret"))],
    )

    with pytest.raises(DolphinSchedulerResponseError, match="authentication was rejected"):
        make_client().start_workflow(9001)


@pytest.mark.parametrize("error", [URLError("connection refused"), TimeoutError()])
def test_transport_errors_are_explicit(monkeypatch: pytest.MonkeyPatch, error: Exception) -> None:
    install_responses(monkeypatch, [error])

    with pytest.raises(DolphinSchedulerUnavailableError):
        make_client().start_workflow(9001)


def test_business_error_is_not_success(monkeypatch: pytest.MonkeyPatch) -> None:
    install_responses(monkeypatch, [FakeResponse(None, code=1)])

    with pytest.raises(DolphinSchedulerResponseError, match="rejected"):
        make_client().start_workflow(9001)


def test_missing_configuration_is_explicit(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = install_responses(monkeypatch, [])
    client = DolphinSchedulerClient(base_url="", project_code=0, token="")

    with pytest.raises(DolphinSchedulerConfigurationError):
        client.start_workflow(9001)
    assert calls == []


def test_run_status_includes_quality_task_outcomes(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = install_responses(
        monkeypatch,
        [
            FakeResponse(
                {
                    "id": 42,
                    "workflowDefinitionCode": 9001,
                    "state": "FAILURE",
                    "startTime": None,
                    "endTime": None,
                }
            ),
            FakeResponse(
                {
                    "totalList": [
                        {"name": "dwlle-quality:quality-1:not_null", "state": "FAILURE"},
                        {"name": "ordinary-sql", "state": "SUCCESS"},
                        {"name": "dwlle-quality:quality-2:row_count", "state": "SUCCESS"},
                    ]
                }
            ),
        ],
    )

    snapshot = make_client().get_workflow_run("42")

    outcomes = [
        (result.node_id, result.rule, result.status) for result in snapshot.quality_results
    ]
    assert outcomes == [
        ("quality-1", "not_null", "failed"),
        ("quality-2", "row_count", "passed"),
    ]
    assert "task-instances" in calls[1][0].full_url
    assert "workflowInstanceId=42" in calls[1][0].full_url
