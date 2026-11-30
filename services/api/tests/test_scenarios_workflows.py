from fastapi.testclient import TestClient

from tests.conftest import FakeDolphinScheduler, auth_headers
from tests.test_data_assets import asset_payload, binding_payload


def create_workspace(client: TestClient, tenant: str = "tenant-a") -> int:
    response = client.post(
        "/api/v1/workspaces",
        headers=auth_headers(f"{tenant}-admin"),
        json={"tenant_id": tenant, "workspace_key": "retail", "name": "零售经营分析"},
    )
    assert response.status_code == 201
    return response.json()["id"]


def test_scenario_and_workflow_publish(client: TestClient) -> None:
    workspace_id = create_workspace(client)
    scenario_response = client.post(
        "/api/v1/scenarios",
        headers=auth_headers(),
        json={
            "workspace_id": workspace_id,
            "scenario_key": "fulfillment",
            "name": "订单履约分析",
            "owner": "陈默",
            "sla": "每天 06:00 前就绪",
        },
    )
    assert scenario_response.status_code == 201
    scenario_id = scenario_response.json()["id"]

    workflow_response = client.post(
        "/api/v1/workflows",
        headers=auth_headers(),
        json={
            "workspace_id": workspace_id,
            "scenario_id": scenario_id,
            "workflow_key": "orders-daily",
            "name": "订单每日入湖",
            "owner": "陈默",
        },
    )
    assert workflow_response.status_code == 201
    workflow_id = workflow_response.json()["id"]
    assert workflow_response.json()["current_version"] == 0

    publish_response = client.post(
        f"/api/v1/workflows/{workflow_id}/publish",
        headers=auth_headers(),
        json={
            "definition": {
                "nodes": [
                    {
                        "id": "sql-1",
                        "type": "trino_sql",
                        "name": "转换订单",
                        "config": {"sql": "SELECT 1 AS id", "output_asset_id": None},
                        "inputs": [],
                        "outputs": [],
                    }
                ],
                "edges": [],
            }
        },
    )
    assert publish_response.status_code == 200
    version = publish_response.json()
    assert version["version"] == 1
    assert version["status"] == "published"
    assert version["definition"]["nodes"][0]["id"] == "sql-1"
    assert version["external_workflow_code"] == 1001
    assert version["published_at"] is not None

    versions_response = client.get(
        f"/api/v1/workflows/{workflow_id}/versions",
        headers=auth_headers(),
    )
    assert versions_response.status_code == 200
    assert len(versions_response.json()) == 1
    assert versions_response.json()[0]["external_workflow_code"] == 1001

    workflow_get = client.get(
        f"/api/v1/workflows/{workflow_id}",
        headers=auth_headers(),
    )
    assert workflow_get.json()["status"] == "published"
    assert workflow_get.json()["current_version"] == 1


def test_rollback_creates_new_immutable_version_and_ds_mapping(client: TestClient) -> None:
    workspace_id = create_workspace(client)
    workflow_response = client.post(
        "/api/v1/workflows",
        headers=auth_headers(),
        json={"workspace_id": workspace_id, "workflow_key": "rollback", "name": "版本回滚"},
    )
    workflow_id = workflow_response.json()["id"]
    for sql in ("SELECT 1 AS id", "SELECT 2 AS id"):
        response = client.post(
            f"/api/v1/workflows/{workflow_id}/publish",
            headers=auth_headers(),
            json={
                "definition": {
                    "nodes": [{"id": "sql", "type": "trino_sql", "config": {"sql": sql}}],
                    "edges": [],
                }
            },
        )
        assert response.status_code == 200

    rollback_response = client.post(
        f"/api/v1/workflows/{workflow_id}/rollback",
        headers=auth_headers(),
        json={"target_version": 1},
    )

    assert rollback_response.status_code == 200
    rolled_back = rollback_response.json()
    assert rolled_back["version"] == 3
    assert rolled_back["external_workflow_code"] == 1003
    assert rolled_back["definition"]["nodes"][0]["config"]["sql"] == "SELECT 1 AS id"
    versions = client.get(
        f"/api/v1/workflows/{workflow_id}/versions", headers=auth_headers()
    ).json()
    assert [version["version"] for version in versions] == [3, 2, 1]
    assert versions[1]["definition"]["nodes"][0]["config"]["sql"] == "SELECT 2 AS id"
    assert versions[1]["external_workflow_code"] == 1002
    assert versions[2]["definition"]["nodes"][0]["config"]["sql"] == "SELECT 1 AS id"
    assert versions[2]["external_workflow_code"] == 1001
    workflow = client.get(f"/api/v1/workflows/{workflow_id}", headers=auth_headers()).json()
    assert workflow["current_version"] == 3

    missing = client.post(
        f"/api/v1/workflows/{workflow_id}/rollback",
        headers=auth_headers(),
        json={"target_version": 99},
    )
    assert missing.status_code == 404


def test_schedule_updates_current_ds_mapping_and_manual_disables(
    client: TestClient, ds_client: FakeDolphinScheduler
) -> None:
    workspace_id = create_workspace(client)
    workflow_response = client.post(
        "/api/v1/workflows",
        headers=auth_headers(),
        json={"workspace_id": workspace_id, "workflow_key": "scheduled", "name": "定时工作流"},
    )
    workflow_id = workflow_response.json()["id"]
    publish_response = client.post(
        f"/api/v1/workflows/{workflow_id}/publish",
        headers=auth_headers(),
        json={
            "definition": {
                "nodes": [{"id": "sql", "type": "trino_sql", "config": {"sql": "SELECT 1"}}],
                "edges": [],
            }
        },
    )
    assert publish_response.status_code == 200

    schedule_response = client.put(
        f"/api/v1/workflows/{workflow_id}/schedule",
        headers=auth_headers(),
        json={"schedule": "0 0 6 * * ? *"},
    )
    assert schedule_response.status_code == 200
    assert schedule_response.json()["schedule"] == "0 0 6 * * ? *"
    assert ds_client.schedules == {1001: "0 0 6 * * ? *"}

    manual_response = client.put(
        f"/api/v1/workflows/{workflow_id}/schedule",
        headers=auth_headers(),
        json={"schedule": "manual"},
    )
    assert manual_response.status_code == 200
    assert manual_response.json()["schedule"] == "manual"
    assert ds_client.schedules == {1001: "manual"}


def test_trino_ctas_quality_template_creates_publishable_workflow(client: TestClient) -> None:
    workspace_id = create_workspace(client)
    asset_response = client.post(
        "/api/v1/dataassets", headers=auth_headers(), json=asset_payload(workspace_id)
    )
    asset_id = asset_response.json()["id"]
    binding_response = client.put(
        f"/api/v1/dataassets/{asset_id}/bindings/development",
        headers=auth_headers(),
        json=binding_payload("development"),
    )
    assert binding_response.status_code == 200

    template_response = client.post(
        "/api/v1/workflow-templates/trino-ctas-quality/workflows",
        headers=auth_headers(),
        json={
            "workspace_id": workspace_id,
            "workflow_key": "ctas-quality",
            "name": "CTAS 与质量检查",
            "dataset_asset_id": asset_id,
            "source_table": "iceberg.raw.orders",
            "target_table": "iceberg.curated.orders",
            "column": "id",
        },
    )

    assert template_response.status_code == 201
    created = template_response.json()
    workflow = created["workflow"]
    definition = created["definition"]
    assert workflow["status"] == "draft"
    assert workflow["current_version"] == 0
    assert [node["type"] for node in definition["nodes"]] == ["trino_sql", "quality_check"]
    ctas = definition["nodes"][0]
    quality = definition["nodes"][1]
    assert ctas["config"]["sql"] == (
        'CREATE TABLE "iceberg"."curated"."orders" AS '
        'SELECT * FROM "iceberg"."raw"."orders"'
    )
    assert ctas["outputs"] == [asset_id]
    assert quality["config"] == {
        "rule": "not_null",
        "dataset_asset_id": asset_id,
        "column": "id",
    }
    assert quality["inputs"] == [asset_id]
    assert definition["edges"] == [{"source": "ctas", "target": "quality"}]

    publish_response = client.post(
        f"/api/v1/workflows/{workflow['id']}/publish",
        headers=auth_headers(),
        json={"definition": definition},
    )
    assert publish_response.status_code == 200
    assert publish_response.json()["external_workflow_code"] == 1001
    run_response = client.post(
        f"/api/v1/workflows/{workflow['id']}/runs", headers=auth_headers()
    )
    assert run_response.status_code == 201
    assert run_response.json()["workflow_version_id"] == publish_response.json()["id"]


def test_workflow_rejects_cycle(client: TestClient) -> None:
    workspace_id = create_workspace(client)
    workflow_response = client.post(
        "/api/v1/workflows",
        headers=auth_headers(),
        json={"workspace_id": workspace_id, "workflow_key": "cycle", "name": "循环工作流"},
    )
    workflow_id = workflow_response.json()["id"]

    response = client.post(
        f"/api/v1/workflows/{workflow_id}/publish",
        headers=auth_headers(),
        json={
            "definition": {
                "nodes": [
                    {"id": "a", "type": "trino_sql", "config": {"sql": "SELECT 1"}},
                    {
                        "id": "b",
                        "type": "quality_check",
                        "config": {"rule": "not_null", "dataset_asset_id": 1, "column": "id"},
                        "inputs": [1],
                    },
                ],
                "edges": [
                    {"source": "a", "target": "b"},
                    {"source": "b", "target": "a"},
                ],
            }
        },
    )
    assert response.status_code == 422
    assert response.json()["detail"] == "Workflow contains a cycle"


def test_workflow_tenant_isolation(client: TestClient) -> None:
    workspace_id = create_workspace(client)
    workflow_response = client.post(
        "/api/v1/workflows",
        headers=auth_headers(),
        json={"workspace_id": workspace_id, "workflow_key": "private", "name": "租户私有工作流"},
    )
    workflow_id = workflow_response.json()["id"]

    response = client.get(
        f"/api/v1/workflows/{workflow_id}",
        headers=auth_headers("tenant-b-admin"),
    )
    assert response.status_code == 403

    list_response = client.get(
        "/api/v1/workflows",
        headers=auth_headers("tenant-b-admin"),
        params={"workspace_id": workspace_id},
    )
    assert list_response.status_code == 403
