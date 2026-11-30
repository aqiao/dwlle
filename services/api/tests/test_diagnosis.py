import json
from copy import deepcopy
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.clients.bedrock import BedrockModelProvider, get_model_provider
from app.clients.dolphinscheduler import DSRunSnapshot, DSTaskLog
from app.models.diagnosis import DiagnosisFeedback
from app.models.workflow import WorkflowVersion
from app.schemas.diagnosis import ModelDiagnosis
from app.services.model import (
    DiagnosisContext,
    ModelResponseError,
    ModelUnavailableError,
)
from app.services.redaction import redact_text
from tests.conftest import FakeDolphinScheduler, auth_headers
from tests.test_runs import create_published_workflow, publish_next_version


class FakeModelProvider:
    def __init__(self, response: ModelDiagnosis | Exception) -> None:
        self.response = response
        self.contexts: list[DiagnosisContext] = []

    @property
    def name(self) -> str:
        return "fake"

    def diagnose(self, context: DiagnosisContext) -> ModelDiagnosis:
        self.contexts.append(context)
        if isinstance(self.response, Exception):
            raise self.response
        return self.response


class FakeBedrockRuntime:
    def __init__(self, response: dict[str, object] | Exception) -> None:
        self.response = response
        self.requests: list[dict[str, object]] = []

    def converse(self, **kwargs: object) -> dict[str, object]:
        self.requests.append(kwargs)
        if isinstance(self.response, Exception):
            raise self.response
        return self.response


def make_context() -> DiagnosisContext:
    reference = "run:1:error_summary"
    return DiagnosisContext(
        run={"id": 1, "status": "failed"},
        logs=[],
        recent_runs=[],
        workflow_version={"id": 1, "version": 1},
        recent_change={"initial_version": True},
        evidence={reference: "Trino SQL syntax error"},
    )


def model_response(reference: str) -> ModelDiagnosis:
    return ModelDiagnosis.model_validate(
        {
            "summary": "The Trino task failed while parsing SQL.",
            "root_cause_candidates": [
                {"cause": "The SQL may contain a syntax error", "evidence_references": [reference]}
            ],
            "suggestions": ["Inspect the SQL and correct it manually before the next run"],
        }
    )


def create_failed_run(
    client: TestClient, ds_client: FakeDolphinScheduler, *, two_versions: bool = False
) -> tuple[int, int, int]:
    workspace_id, workflow_id, version_id = create_published_workflow(client)
    if two_versions:
        version_id = publish_next_version(client, workflow_id)
    first_run = client.post(f"/api/v1/workflows/{workflow_id}/runs", headers=auth_headers())
    run_id = first_run.json()["id"]
    external_workflow_code = 1002 if two_versions else 1001
    ds_client.snapshots[str(run_id)] = DSRunSnapshot(
        external_run_id=str(run_id),
        external_workflow_code=external_workflow_code,
        status="failed",
        started_at=datetime(2026, 11, 30, 10, 0, tzinfo=UTC),
        finished_at=datetime(2026, 11, 30, 10, 1, tzinfo=UTC),
        error_summary="Trino SQL syntax error token=do-not-return",
    )
    synced = client.post(f"/api/v1/runs/{run_id}/sync", headers=auth_headers())
    assert synced.status_code == 200
    return workspace_id, run_id, version_id


def test_model_diagnosis_uses_redacted_bounded_context_and_evidence(
    client: TestClient, ds_client: FakeDolphinScheduler, db_session: Session
) -> None:
    _, run_id, version_id = create_failed_run(client, ds_client, two_versions=True)
    version = db_session.get(WorkflowVersion, version_id)
    assert version is not None
    definition = deepcopy(version.definition)
    definition["nodes"][0]["config"]["sql"] = "SELECT 1 -- password=do-not-return"
    version.definition = definition
    db_session.commit()
    ds_client.logs[str(run_id)] = [
        DSTaskLog(
            task_instance_id=501,
            task_name="sql-1",
            state="FAILURE",
            started_at=None,
            finished_at=None,
            message="Syntax error password=do-not-return " + "x" * 5000,
        )
    ]
    reference = f"run:{run_id}:task:501"
    provider = FakeModelProvider(model_response(reference))
    client.app.dependency_overrides[get_model_provider] = lambda: provider

    response = client.get(f"/api/v1/runs/{run_id}/diagnosis", headers=auth_headers())

    assert response.status_code == 200
    body = response.json()
    assert body["source"] == "model"
    assert body["model_provider"] == "fake"
    assert body["evidence_references"] == [reference]
    assert body["root_cause_candidates"][0]["evidence_references"] == [reference]
    assert len(body["root_cause_candidates"]) <= 3
    assert "do-not-return" not in response.text
    assert len(provider.contexts) == 1
    context = provider.contexts[0]
    assert len(context.logs) == 1
    assert len(context.logs[0]["message"]) == 2000
    assert context.workflow_version["version"] == 2
    assert context.recent_change["from_version"] == 1
    assert context.recent_change["to_version"] == 2
    serialized = json.dumps(context.__dict__)
    assert "do-not-return" not in serialized
    assert "[REDACTED]" in serialized


def test_diagnosis_context_includes_recent_run_metadata(
    client: TestClient, ds_client: FakeDolphinScheduler
) -> None:
    _, workflow_id, _ = create_published_workflow(client)
    previous_run = client.post(
        f"/api/v1/workflows/{workflow_id}/runs", headers=auth_headers()
    ).json()
    current_run = client.post(
        f"/api/v1/workflows/{workflow_id}/runs", headers=auth_headers()
    ).json()
    ds_client.snapshots[str(current_run["id"])] = DSRunSnapshot(
        external_run_id=str(current_run["id"]),
        external_workflow_code=1001,
        status="failed",
        started_at=None,
        finished_at=None,
        error_summary="Trino SQL syntax error",
    )
    synced = client.post(
        f"/api/v1/runs/{current_run['id']}/sync", headers=auth_headers()
    )
    assert synced.status_code == 200
    provider = FakeModelProvider(
        model_response(f"run:{current_run['id']}:error_summary")
    )
    client.app.dependency_overrides[get_model_provider] = lambda: provider

    response = client.get(
        f"/api/v1/runs/{current_run['id']}/diagnosis", headers=auth_headers()
    )

    assert response.status_code == 200
    recent_runs = provider.contexts[0].recent_runs
    assert [item["id"] for item in recent_runs] == [previous_run["id"]]
    assert recent_runs[0]["status"] == "queued"
    assert recent_runs[0]["trigger_type"] == "manual"


@pytest.mark.parametrize(
    "provider_response",
    [
        ModelUnavailableError("model unavailable"),
        model_response("run:999:task:not-collected"),
    ],
)
def test_unavailable_or_ungrounded_model_preserves_rule_fallback(
    client: TestClient,
    ds_client: FakeDolphinScheduler,
    provider_response: ModelDiagnosis | Exception,
) -> None:
    _, run_id, _ = create_failed_run(client, ds_client)
    provider = FakeModelProvider(provider_response)
    client.app.dependency_overrides[get_model_provider] = lambda: provider

    response = client.get(f"/api/v1/runs/{run_id}/diagnosis", headers=auth_headers())

    assert response.status_code == 200
    body = response.json()
    assert body["source"] == "rule"
    assert body["model_provider"] is None
    assert body["summary"] == "DS 执行失败：SQL 错误"
    assert body["evidence_references"] == [f"run:{run_id}:error_summary"]
    assert body["feedback"] is None


def test_feedback_is_persistent_per_user_and_tenant_isolated(
    client: TestClient, ds_client: FakeDolphinScheduler, db_session: Session
) -> None:
    workspace_id, run_id, _ = create_failed_run(client, ds_client)
    assigned = client.put(
        f"/api/v1/workspaces/{workspace_id}/members",
        headers=auth_headers(),
        json={"subject": "tenant-a-viewer", "role": "Viewer"},
    )
    assert assigned.status_code == 200
    viewer_headers = auth_headers("tenant-a-viewer")

    saved = client.put(
        f"/api/v1/runs/{run_id}/diagnosis/feedback",
        headers=viewer_headers,
        json={"helpful": True},
    )
    viewer_diagnosis = client.get(
        f"/api/v1/runs/{run_id}/diagnosis", headers=viewer_headers
    )
    admin_diagnosis = client.get(f"/api/v1/runs/{run_id}/diagnosis", headers=auth_headers())
    updated = client.put(
        f"/api/v1/runs/{run_id}/diagnosis/feedback",
        headers=viewer_headers,
        json={"helpful": False},
    )
    other_tenant = client.put(
        f"/api/v1/runs/{run_id}/diagnosis/feedback",
        headers=auth_headers("tenant-b-admin"),
        json={"helpful": True},
    )

    assert saved.status_code == 200
    assert saved.json()["helpful"] is True
    assert viewer_diagnosis.json()["feedback"]["helpful"] is True
    assert admin_diagnosis.json()["feedback"] is None
    assert updated.json()["helpful"] is False
    assert other_tenant.status_code == 403
    assert db_session.query(DiagnosisFeedback).count() == 1


def test_redaction_removes_quoted_cloud_and_private_key_secrets() -> None:
    raw = (
        'password="do not return" aws_secret_access_key="also do not return" '
        "Authorization: Basic do-not-return\n"
        "-----BEGIN PRIVATE KEY-----\ndo-not-return\n-----END PRIVATE KEY-----"
    )

    redacted = redact_text(raw)

    assert "do-not-return" not in redacted
    assert "do not return" not in redacted
    assert 'password="[REDACTED]"' in redacted
    assert 'aws_secret_access_key="[REDACTED]"' in redacted
    assert "Authorization: [REDACTED]" in redacted
    assert "[REDACTED PRIVATE KEY]" in redacted


def test_bedrock_converse_contract_uses_fixed_model_and_no_tools() -> None:
    reference = "run:1:error_summary"
    runtime = FakeBedrockRuntime(
        {
            "output": {
                "message": {
                    "content": [{"text": model_response(reference).model_dump_json()}]
                }
            }
        }
    )
    provider = BedrockModelProvider(
        region_name="test-region-1",
        model_id="anthropic.claude-sonnet-5-5",
        timeout_seconds=5,
        runtime_client=runtime,
    )

    result = provider.diagnose(make_context())

    assert result.summary.startswith("The Trino task")
    assert len(runtime.requests) == 1
    request = runtime.requests[0]
    assert request["modelId"] == "anthropic.claude-sonnet-5-5"
    assert request["inferenceConfig"] == {"maxTokens": 1200, "temperature": 0}
    assert "tools" not in request
    assert "toolConfig" not in request


def test_bedrock_rejects_more_than_three_candidates() -> None:
    reference = "run:1:error_summary"
    candidates = [
        {"cause": f"cause {index}", "evidence_references": [reference]} for index in range(4)
    ]
    runtime = FakeBedrockRuntime(
        {
            "output": {
                "message": {
                    "content": [
                        {
                            "text": json.dumps(
                                {
                                    "summary": "failure",
                                    "root_cause_candidates": candidates,
                                    "suggestions": ["inspect manually"],
                                }
                            )
                        }
                    ]
                }
            }
        }
    )
    provider = BedrockModelProvider(
        region_name="test-region-1",
        model_id="anthropic.claude-sonnet-5-5",
        timeout_seconds=5,
        runtime_client=runtime,
    )

    with pytest.raises(ModelResponseError):
        provider.diagnose(make_context())
