import json
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.clients.dolphinscheduler import DSQualityResult, DSRunSnapshot
from app.models.quality import QualityResult
from app.schemas.workflow import WorkflowDefinition
from app.services.components import ComponentValidationError, validate_component_node
from app.services.dolphinscheduler_compiler import DolphinSchedulerCompiler
from app.services.quality import QualityResultService
from tests.conftest import FakeDolphinScheduler, auth_headers
from tests.test_data_assets import binding_payload, create_asset, create_workspace
from tests.test_minimum_closure import create_quality_workflow, quality_definition


@pytest.mark.parametrize(
    ("config", "expected"),
    [
        (
            {"rule": "not_null", "dataset_asset_id": 7, "column": "id"},
            'COUNT(*) FILTER (WHERE "id" IS NULL) = 0',
        ),
        (
            {"rule": "unique", "dataset_asset_id": 7, "column": "id"},
            'COUNT(DISTINCT "id")',
        ),
        (
            {"rule": "row_count", "dataset_asset_id": 7, "threshold": 10},
            "COUNT(*) >= 10",
        ),
        (
            {
                "rule": "freshness",
                "dataset_asset_id": 7,
                "column": "updated_at",
                "lookback_seconds": 3600,
            },
            'MAX("updated_at") >= CURRENT_TIMESTAMP - INTERVAL \'3600\' SECOND',
        ),
    ],
)
def test_quality_rules_fail_ds_task_on_violation(
    config: dict[str, object], expected: str
) -> None:
    definition = WorkflowDefinition.model_validate(
        {"nodes": [{"id": "quality", "type": "quality_check", "config": config}], "edges": []}
    )

    compiled = DolphinSchedulerCompiler(12).compile(
        workflow_id=1,
        version=1,
        definition=definition,
        quality_table_resolver=lambda asset_id: f"iceberg.curated.asset_{asset_id}",
    )

    params = json.loads(str(compiled.nodes[0].task_definition["taskParams"]))
    assert expected in params["sql"]
    assert f"ELSE CAST('{config['rule']} quality check failed' AS INTEGER)" in params["sql"]
    assert 'FROM "iceberg"."curated"."asset_7"' in params["sql"]


@pytest.mark.parametrize(
    "config",
    [
        {"rule": "not_null", "dataset_asset_id": 7},
        {"rule": "unique", "dataset_asset_id": 7},
        {"rule": "freshness", "dataset_asset_id": 7, "column": "updated_at"},
        {"rule": "row_count", "dataset_asset_id": 7, "threshold": -1},
        {"rule": "row_count", "dataset_asset_id": True},
        {"rule": "freshness", "dataset_asset_id": 7, "column": "updated_at", "lookback_seconds": 0},
    ],
)
def test_quality_rule_specific_fields_are_enforced(config: dict[str, object]) -> None:
    definition = WorkflowDefinition.model_validate(
        {"nodes": [{"id": "quality", "type": "quality_check", "config": config}], "edges": []}
    )
    with pytest.raises(ComponentValidationError, match="Invalid config"):
        validate_component_node(definition.nodes[0])


def create_quality_run(client: TestClient) -> tuple[int, int]:
    workspace_id = create_workspace(client)
    asset_id = create_asset(client, workspace_id)["id"]
    binding = client.put(
        f"/api/v1/dataassets/{asset_id}/bindings/test",
        headers=auth_headers(),
        json=binding_payload("test"),
    )
    assert binding.status_code == 200
    workflow_id = create_quality_workflow(client, workspace_id)
    published = client.post(
        f"/api/v1/workflows/{workflow_id}/publish",
        headers=auth_headers(),
        json=quality_definition(asset_id),
    )
    assert published.status_code == 200
    run = client.post(f"/api/v1/workflows/{workflow_id}/runs", headers=auth_headers())
    assert run.status_code == 201
    return run.json()["id"], asset_id


def test_quality_result_is_persistent_idempotent_and_run_scoped(
    client: TestClient, db_session: Session
) -> None:
    run_id, asset_id = create_quality_run(client)
    service = QualityResultService(db_session)
    first = service.record(
        run_id=run_id,
        node_id="quality-1",
        rule="not_null",
        status="failed",
        violation_count=2,
        observed_value="2 null rows",
        error_summary="not_null quality check failed",
    )
    repeated = service.record(
        run_id=run_id,
        node_id="quality-1",
        rule="not_null",
        status="failed",
        violation_count=2,
        observed_value="2 null rows",
        error_summary="not_null quality check failed",
    )

    assert repeated.id == first.id
    assert first.run_id == run_id
    assert first.node_id == "quality-1"
    assert first.rule == "not_null"
    assert first.dataset_asset_id == asset_id
    assert db_session.scalar(select(func.count()).select_from(QualityResult)) == 1
    response = client.get(f"/api/v1/runs/{run_id}/quality-results", headers=auth_headers())
    assert response.status_code == 200
    assert response.json()[0]["status"] == "failed"
    assert response.json()[0]["violation_count"] == 2
    cross_tenant = client.get(
        f"/api/v1/runs/{run_id}/quality-results", headers=auth_headers("tenant-b-admin")
    )
    assert cross_tenant.status_code == 403


def test_quality_result_rejects_node_outside_published_run(db_session: Session) -> None:
    with pytest.raises(ValueError, match="Run or published workflow version"):
        QualityResultService(db_session).record(
            run_id=999,
            node_id="quality-1",
            rule="not_null",
            status="passed",
        )



def test_run_sync_persists_adapter_reported_quality_failure(
    client: TestClient, ds_client: FakeDolphinScheduler
) -> None:
    run_id, _ = create_quality_run(client)
    ds_client.snapshots["1"] = DSRunSnapshot(
        external_run_id="1",
        external_workflow_code=1001,
        status="failed",
        started_at=datetime(2026, 11, 30, 10, 0, tzinfo=UTC),
        finished_at=datetime(2026, 11, 30, 10, 1, tzinfo=UTC),
        error_summary="quality failed",
        quality_results=(
            DSQualityResult(
                node_id="quality-1",
                rule="not_null",
                status="failed",
                violation_count=1,
                observed_value="1 null row",
                error_summary="not_null quality check failed",
            ),
        ),
    )

    synced = client.post(f"/api/v1/runs/{run_id}/sync", headers=auth_headers())
    results = client.get(f"/api/v1/runs/{run_id}/quality-results", headers=auth_headers())

    assert synced.status_code == 200
    assert results.status_code == 200
    assert results.json()[0]["node_id"] == "quality-1"
    assert results.json()[0]["status"] == "failed"
    assert results.json()[0]["violation_count"] == 1
