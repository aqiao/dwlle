import json
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal, Protocol, cast
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from app.config import settings
from app.schemas.run import RunStatus


class DolphinSchedulerError(Exception):
    http_status = 502

    def __init__(self, public_message: str) -> None:
        super().__init__(public_message)
        self.public_message = public_message


class DolphinSchedulerConfigurationError(DolphinSchedulerError):
    http_status = 503


class DolphinSchedulerUnavailableError(DolphinSchedulerError):
    http_status = 503


class DolphinSchedulerResponseError(DolphinSchedulerError):
    http_status = 502


@dataclass(frozen=True)
class DSWorkflowNode:
    node_id: str
    task_definition: dict[str, object]


@dataclass(frozen=True)
class DSWorkflowEdge:
    source: str
    target: str


@dataclass(frozen=True)
class DSWorkflowDefinition:
    name: str
    description: str
    nodes: list[DSWorkflowNode]
    edges: list[DSWorkflowEdge]


@dataclass(frozen=True)
class DSRunSnapshot:
    external_run_id: str
    external_workflow_code: int
    status: RunStatus
    started_at: datetime | None
    finished_at: datetime | None
    error_summary: str


@dataclass(frozen=True)
class DSTaskLog:
    task_instance_id: int
    task_name: str
    state: str
    started_at: datetime | None
    finished_at: datetime | None
    message: str


class DolphinSchedulerGateway(Protocol):
    def create_workflow(self, definition: DSWorkflowDefinition) -> int: ...

    def start_workflow(self, workflow_code: int) -> str: ...

    def get_workflow_run(self, external_run_id: str) -> DSRunSnapshot: ...

    def get_task_logs(self, external_run_id: str, limit: int = 100) -> list[DSTaskLog]: ...


class DolphinSchedulerClient:
    def __init__(
        self,
        *,
        base_url: str,
        project_code: int,
        token: str,
        timeout_seconds: float = 10.0,
        tenant_code: str = "default",
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.project_code = project_code
        self.token = token
        self.timeout_seconds = timeout_seconds
        self.tenant_code = tenant_code

    def create_workflow(self, definition: DSWorkflowDefinition) -> int:
        task_codes = self._generate_task_codes(len(definition.nodes))
        codes = {
            node.node_id: code for node, code in zip(definition.nodes, task_codes, strict=True)
        }
        task_definitions: list[dict[str, object]] = []
        for node, code in zip(definition.nodes, task_codes, strict=True):
            task_definition = dict(node.task_definition)
            task_definition["code"] = code
            task_definitions.append(task_definition)

        targets = {edge.target for edge in definition.edges}
        relations = [
            self._task_relation(0, codes[node.node_id])
            for node in definition.nodes
            if node.node_id not in targets
        ]
        relations.extend(
            self._task_relation(codes[edge.source], codes[edge.target]) for edge in definition.edges
        )
        locations = [
            {"taskCode": code, "x": 100 + (index % 4) * 240, "y": 100 + (index // 4) * 160}
            for index, code in enumerate(task_codes)
        ]
        data = self._request(
            f"projects/{self.project_code}/workflow-definition",
            method="POST",
            form={
                "name": definition.name,
                "description": definition.description,
                "globalParams": "[]",
                "locations": self._json(locations),
                "timeout": "0",
                "taskRelationJson": self._json(relations),
                "taskDefinitionJson": self._json(task_definitions),
                "executionType": "PARALLEL",
            },
        )
        workflow_code = self._required_int(self._object(data, "create workflow"), "code")
        self._request(
            f"projects/{self.project_code}/workflow-definition/{workflow_code}/release",
            method="POST",
            form={"releaseState": "ONLINE"},
        )
        return workflow_code

    def start_workflow(self, workflow_code: int) -> str:
        now = datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%S")
        data = self._request(
            f"projects/{self.project_code}/executors/start-workflow-instance",
            method="POST",
            form={
                "workflowDefinitionCode": str(workflow_code),
                "scheduleTime": f"{now},{now}",
                "failureStrategy": "END",
                "warningType": "NONE",
                "workflowInstancePriority": "MEDIUM",
                "workerGroup": "default",
                "tenantCode": self.tenant_code,
                "environmentCode": "-1",
                "execType": "START_PROCESS",
                "dryRun": "0",
            },
        )
        if not isinstance(data, list) or not data:
            raise DolphinSchedulerResponseError(
                "DolphinScheduler did not return a workflow instance ID"
            )
        return str(self._integer(data[0], "workflow instance ID"))

    def get_workflow_run(self, external_run_id: str) -> DSRunSnapshot:
        run_id = self._positive_decimal(external_run_id, "workflow instance ID")
        data = self._object(
            self._request(f"projects/{self.project_code}/workflow-instances/{run_id}"),
            "workflow instance",
        )
        returned_id = self._required_int(data, "id")
        if returned_id != run_id:
            raise DolphinSchedulerResponseError(
                "DolphinScheduler returned a different workflow instance"
            )
        workflow_code = self._required_int(data, "workflowDefinitionCode")
        state = data.get("state")
        if not isinstance(state, str):
            raise DolphinSchedulerResponseError("DolphinScheduler run state is missing")
        status = self._run_status(state)
        error_summary = ""
        if status == "failed":
            remote_message = data.get("message")
            error_summary = (
                remote_message.strip()
                if isinstance(remote_message, str) and remote_message.strip()
                else f"DS workflow instance {run_id} state={state}"
            )[:1000]
        return DSRunSnapshot(
            external_run_id=str(run_id),
            external_workflow_code=workflow_code,
            status=status,
            started_at=self._datetime(data.get("startTime")),
            finished_at=self._datetime(data.get("endTime")),
            error_summary=error_summary,
        )

    def get_task_logs(self, external_run_id: str, limit: int = 100) -> list[DSTaskLog]:
        run_id = self._positive_decimal(external_run_id, "workflow instance ID")
        if not 1 <= limit <= 100:
            raise DolphinSchedulerResponseError("Task log limit must be between 1 and 100")
        query = urlencode({"workflowInstanceId": run_id, "pageNo": 1, "pageSize": limit})
        page = self._object(
            self._request(f"projects/{self.project_code}/task-instances?{query}"),
            "task instance page",
        )
        items = page.get("totalList")
        if not isinstance(items, list):
            raise DolphinSchedulerResponseError("DolphinScheduler task instance list is invalid")

        logs: list[DSTaskLog] = []
        for item in items[:limit]:
            task = self._object(item, "task instance")
            task_instance_id = self._required_int(task, "id")
            if task_instance_id <= 0:
                raise DolphinSchedulerResponseError("DolphinScheduler task instance ID is invalid")
            task_name = task.get("name", "")
            state = task.get("state", "")
            if not isinstance(task_name, str) or not isinstance(state, str):
                raise DolphinSchedulerResponseError("DolphinScheduler task metadata is invalid")
            log_query = urlencode(
                {"taskInstanceId": task_instance_id, "skipLineNum": 0, "limit": 1000}
            )
            message = self._request(f"log/detail?{log_query}")
            if message is None:
                message = ""
            if not isinstance(message, str):
                raise DolphinSchedulerResponseError("DolphinScheduler task log is invalid")
            logs.append(
                DSTaskLog(
                    task_instance_id=task_instance_id,
                    task_name=task_name,
                    state=state,
                    started_at=self._datetime(task.get("startTime")),
                    finished_at=self._datetime(task.get("endTime")),
                    message=message,
                )
            )
        return logs

    def _generate_task_codes(self, count: int) -> list[int]:
        if count == 0:
            raise DolphinSchedulerResponseError("A workflow must contain at least one task")
        query = urlencode({"genNum": count})
        data = self._request(
            f"projects/{self.project_code}/task-definition/gen-task-codes?{query}"
        )
        if not isinstance(data, list) or len(data) != count:
            raise DolphinSchedulerResponseError(
                "DolphinScheduler returned an invalid task code list"
            )
        codes = [self._integer(item, "task code") for item in data]
        if len(set(codes)) != count or any(code <= 0 for code in codes):
            raise DolphinSchedulerResponseError(
                "DolphinScheduler returned duplicate or invalid task codes"
            )
        return codes

    def _request(
        self,
        path: str,
        *,
        method: Literal["GET", "POST"] = "GET",
        form: dict[str, str] | None = None,
    ) -> object:
        if not self.base_url or self.project_code <= 0 or not self.token:
            raise DolphinSchedulerConfigurationError(
                "DolphinScheduler base URL, project code, and API token must be configured"
            )
        if self.timeout_seconds <= 0:
            raise DolphinSchedulerConfigurationError(
                "DolphinScheduler timeout must be greater than zero"
            )
        body = urlencode(form).encode() if form is not None else None
        headers = {"Accept": "application/json", "token": self.token}
        if body is not None:
            headers["Content-Type"] = "application/x-www-form-urlencoded"
        request = Request(f"{self.base_url}/{path}", data=body, headers=headers, method=method)
        try:
            with urlopen(request, timeout=self.timeout_seconds) as response:
                raw = response.read(2_000_001)
        except HTTPError as error:
            if error.code in (401, 403):
                raise DolphinSchedulerResponseError(
                    "DolphinScheduler authentication was rejected"
                ) from error
            raise DolphinSchedulerResponseError(
                f"DolphinScheduler request failed with HTTP {error.code}"
            ) from error
        except TimeoutError as error:
            raise DolphinSchedulerUnavailableError("DolphinScheduler request timed out") from error
        except URLError as error:
            raise DolphinSchedulerUnavailableError("DolphinScheduler is unavailable") from error
        if len(raw) > 2_000_000:
            raise DolphinSchedulerResponseError("DolphinScheduler response is too large")
        try:
            payload = json.loads(raw)
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise DolphinSchedulerResponseError(
                "DolphinScheduler returned an invalid JSON response"
            ) from error
        envelope = self._object(payload, "response")
        code = envelope.get("code")
        if code != 0:
            raise DolphinSchedulerResponseError("DolphinScheduler rejected the request")
        return envelope.get("data")

    @staticmethod
    def _task_relation(pre_task_code: int, post_task_code: int) -> dict[str, object]:
        return {
            "name": "",
            "preTaskCode": pre_task_code,
            "preTaskVersion": 0 if pre_task_code == 0 else 1,
            "postTaskCode": post_task_code,
            "postTaskVersion": 1,
            "conditionType": "NONE",
            "conditionParams": {},
        }

    @staticmethod
    def _run_status(state: str) -> RunStatus:
        statuses: dict[str, RunStatus] = {
            "SUBMITTED_SUCCESS": "queued",
            "SERIAL_WAIT": "queued",
            "DELAY_EXECUTION": "queued",
            "WAIT_TO_RUN": "queued",
            "RUNNING_EXECUTION": "running",
            "READY_PAUSE": "running",
            "PAUSE": "running",
            "READY_STOP": "running",
            "SUCCESS": "succeeded",
            "FORCED_SUCCESS": "succeeded",
            "FAILURE": "failed",
            "NEED_FAULT_TOLERANCE": "failed",
            "STOP": "cancelled",
        }
        try:
            return statuses[state]
        except KeyError as error:
            raise DolphinSchedulerResponseError(
                f"DolphinScheduler returned unsupported run state {state}"
            ) from error

    @staticmethod
    def _datetime(value: object) -> datetime | None:
        if value is None or value == "":
            return None
        if not isinstance(value, str):
            raise DolphinSchedulerResponseError("DolphinScheduler returned an invalid timestamp")
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError as error:
            raise DolphinSchedulerResponseError(
                "DolphinScheduler returned an invalid timestamp"
            ) from error
        return parsed.replace(tzinfo=UTC) if parsed.tzinfo is None else parsed

    @staticmethod
    def _json(value: object) -> str:
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"))

    @staticmethod
    def _object(value: object, context: str) -> dict[str, object]:
        if not isinstance(value, dict):
            raise DolphinSchedulerResponseError(f"DolphinScheduler {context} response is invalid")
        return cast(dict[str, object], value)

    @staticmethod
    def _integer(value: object, context: str) -> int:
        if isinstance(value, bool) or not isinstance(value, int):
            raise DolphinSchedulerResponseError(f"DolphinScheduler {context} is invalid")
        return value

    @classmethod
    def _required_int(cls, value: dict[str, object], key: str) -> int:
        return cls._integer(value.get(key), key)

    @staticmethod
    def _positive_decimal(value: str, context: str) -> int:
        try:
            parsed = int(value)
        except ValueError as error:
            raise DolphinSchedulerResponseError(f"DolphinScheduler {context} is invalid") from error
        if parsed <= 0:
            raise DolphinSchedulerResponseError(f"DolphinScheduler {context} is invalid")
        return parsed


def get_dolphinscheduler_client() -> DolphinSchedulerGateway:
    return DolphinSchedulerClient(
        base_url=settings.ds_base_url,
        project_code=settings.ds_project_code,
        token=settings.ds_token,
        timeout_seconds=settings.ds_timeout_seconds,
        tenant_code=settings.ds_tenant_code,
    )
