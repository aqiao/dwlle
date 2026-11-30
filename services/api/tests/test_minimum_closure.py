import json

from fastapi.testclient import TestClient

from tests.conftest import FakeDolphinScheduler, auth_headers
from tests.test_data_assets import binding_payload, create_asset, create_workspace


def create_quality_workflow(client: TestClient, workspace_id: int) -> int:
    response = client.post(
        "/api/v1/workflows",
        headers=auth_headers(),
        json={
            "workspace_id": workspace_id,
            "workflow_key": "orders-quality",
            "name": "订单质量检查",
            "environment": "test",
        },
    )
    assert response.status_code == 201
    return response.json()["id"]


def quality_definition(asset_id: int) -> dict[str, object]:
    return {
        "definition": {
            "nodes": [
                {
                    "id": "sql-1",
                    "type": "trino_sql",
                    "name": "读取订单",
                    "config": {"sql": "SELECT 1 AS id"},
                    "inputs": [],
                    "outputs": [asset_id],
                },
                {
                    "id": "quality-1",
                    "type": "quality_check",
                    "name": "ID 非空",
                    "config": {
                        "rule": "not_null",
                        "dataset_asset_id": asset_id,
                        "column": "id",
                    },
                    "inputs": [asset_id],
                    "outputs": [],
                },
            ],
            "edges": [{"source": "sql-1", "target": "quality-1"}],
        }
    }


def test_publish_resolves_quality_table_from_current_environment(
    client: TestClient, ds_client: FakeDolphinScheduler
) -> None:
    workspace_id = create_workspace(client)
    asset_id = create_asset(client, workspace_id)["id"]
    for environment in ("development", "test"):
        payload = binding_payload(environment)
        payload["table_name"] = f"orders_{environment}"
        response = client.put(
            f"/api/v1/dataassets/{asset_id}/bindings/{environment}",
            headers=auth_headers(),
            json=payload,
        )
        assert response.status_code == 200
    workflow_id = create_quality_workflow(client, workspace_id)

    response = client.post(
        f"/api/v1/workflows/{workflow_id}/publish",
        headers=auth_headers(),
        json=quality_definition(asset_id),
    )

    assert response.status_code == 200
    workflow_code = response.json()["external_workflow_code"]
    quality_task = ds_client.definitions[workflow_code].nodes[1].task_definition
    task_params = json.loads(str(quality_task["taskParams"]))
    assert 'FROM "iceberg"."curated"."orders_test"' in task_params["sql"]
    assert "orders_development" not in task_params["sql"]


def test_publish_rejects_missing_environment_binding(
    client: TestClient, ds_client: FakeDolphinScheduler
) -> None:
    workspace_id = create_workspace(client)
    asset_id = create_asset(client, workspace_id)["id"]
    workflow_id = create_quality_workflow(client, workspace_id)

    response = client.post(
        f"/api/v1/workflows/{workflow_id}/publish",
        headers=auth_headers(),
        json=quality_definition(asset_id),
    )

    assert response.status_code == 422
    assert response.json()["detail"] == "DatasetAsset has no complete table binding for test"
    assert ds_client.definitions == {}
