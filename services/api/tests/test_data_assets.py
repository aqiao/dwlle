from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.data_asset import DataAssetBinding
from app.models.identity import AuditEvent, Role, RoleBinding, User
from tests.conftest import auth_headers


def create_workspace(
    client: TestClient, tenant_id: str = "tenant-a", workspace_key: str = "retail"
) -> int:
    response = client.post(
        "/api/v1/workspaces",
        headers=auth_headers(f"{tenant_id}-admin"),
        json={
            "tenant_id": tenant_id,
            "workspace_key": workspace_key,
            "name": f"{workspace_key} 数据工作空间",
        },
    )
    assert response.status_code == 201
    return response.json()["id"]


def asset_payload(
    workspace_id: int, asset_key: str = "orders", asset_type: str = "dataset"
) -> dict[str, object]:
    return {
        "workspace_id": workspace_id,
        "asset_key": asset_key,
        "name": "订单数据集",
        "asset_type": asset_type,
        "description": "",
        "owner": "",
        "tags": ["orders", "alpha"],
        "config": {"format": "iceberg"},
    }


def create_asset(
    client: TestClient,
    workspace_id: int,
    asset_key: str = "orders",
    asset_type: str = "dataset",
    subject: str = "tenant-a-admin",
) -> dict[str, object]:
    response = client.post(
        "/api/v1/dataassets",
        headers=auth_headers(subject),
        json=asset_payload(workspace_id, asset_key, asset_type),
    )
    assert response.status_code == 201
    return response.json()


def grant_workspace_role(db: Session, subject: str, workspace_id: int, role: Role) -> None:
    user = db.scalar(select(User).where(User.subject == subject))
    assert user is not None
    db.add(
        RoleBinding(
            user_id=user.id,
            tenant_id="tenant-a",
            workspace_id=workspace_id,
            role=role.value,
        )
    )
    db.commit()


def binding_payload(environment: str) -> dict[str, object]:
    return {
        "secret_ref": f"dwlle/{environment}/orders",
        "catalog": "iceberg",
        "database_name": "curated",
        "table_name": "orders",
        "connection_config": {"host": "trino", "port": 8080},
    }


def test_create_list_and_get_data_assets(client: TestClient) -> None:
    workspace_id = create_workspace(client)
    dataset = create_asset(client, workspace_id)
    datasource = create_asset(client, workspace_id, "orders-source", "datasource")

    assert dataset["id"] != datasource["id"]
    assert dataset["workspace_id"] == workspace_id
    assert dataset["asset_type"] == "dataset"
    assert dataset["tags"] == ["orders", "alpha"]
    assert dataset["config"] == {"format": "iceberg"}

    listed = client.get(
        f"/api/v1/dataassets?workspace_id={workspace_id}", headers=auth_headers()
    )
    assert listed.status_code == 200
    assert {item["id"] for item in listed.json()} == {dataset["id"], datasource["id"]}

    fetched = client.get(f"/api/v1/dataassets/{dataset['id']}", headers=auth_headers())
    assert fetched.status_code == 200
    assert fetched.json()["asset_key"] == "orders"


def test_list_requires_workspace_and_duplicate_key_is_rejected(client: TestClient) -> None:
    workspace_id = create_workspace(client)
    create_asset(client, workspace_id)

    missing_workspace = client.get("/api/v1/dataassets", headers=auth_headers())
    duplicate = client.post(
        "/api/v1/dataassets",
        headers=auth_headers(),
        json=asset_payload(workspace_id),
    )

    assert missing_workspace.status_code == 422
    assert duplicate.status_code == 409


def test_file_asset_is_reserved(client: TestClient) -> None:
    workspace_id = create_workspace(client)

    response = client.post(
        "/api/v1/dataassets",
        headers=auth_headers(),
        json=asset_payload(workspace_id, asset_type="file"),
    )

    assert response.status_code == 422
    assert response.json()["detail"] == "File assets are reserved and cannot be created"


def test_binding_put_is_idempotent_and_environments_are_independent(
    client: TestClient, db_session: Session
) -> None:
    workspace_id = create_workspace(client)
    asset = create_asset(client, workspace_id)
    asset_id = asset["id"]

    first = client.put(
        f"/api/v1/dataassets/{asset_id}/bindings/test",
        headers=auth_headers(),
        json=binding_payload("test"),
    )
    repeated = client.put(
        f"/api/v1/dataassets/{asset_id}/bindings/test",
        headers=auth_headers(),
        json=binding_payload("test"),
    )
    production = client.put(
        f"/api/v1/dataassets/{asset_id}/bindings/production",
        headers=auth_headers(),
        json=binding_payload("production"),
    )
    development = client.put(
        f"/api/v1/dataassets/{asset_id}/bindings/development",
        headers=auth_headers(),
        json=binding_payload("development"),
    )
    invalid_environment = client.put(
        f"/api/v1/dataassets/{asset_id}/bindings/staging",
        headers=auth_headers(),
        json=binding_payload("staging"),
    )

    assert first.status_code == 200
    assert repeated.status_code == 200
    assert repeated.json()["id"] == first.json()["id"]
    assert production.status_code == 200
    assert development.status_code == 200
    assert invalid_environment.status_code == 422

    listed = client.get(
        f"/api/v1/dataassets/{asset_id}/bindings", headers=auth_headers()
    )
    assert listed.status_code == 200
    bindings = listed.json()
    assert [item["environment"] for item in bindings] == [
        "development",
        "production",
        "test",
    ]
    assert {item["environment"]: item["secret_ref"] for item in bindings} == {
        "development": "dwlle/development/orders",
        "production": "dwlle/production/orders",
        "test": "dwlle/test/orders",
    }
    binding_count = db_session.scalar(
        select(func.count())
        .select_from(DataAssetBinding)
        .where(DataAssetBinding.asset_id == asset_id)
    )
    assert binding_count == 3


def test_viewer_can_read_but_cannot_write_assets_or_bindings(
    client: TestClient, db_session: Session
) -> None:
    workspace_id = create_workspace(client)
    asset = create_asset(client, workspace_id)
    grant_workspace_role(db_session, "tenant-a-viewer", workspace_id, Role.VIEWER)
    viewer_headers = auth_headers("tenant-a-viewer")

    read_asset = client.get(f"/api/v1/dataassets/{asset['id']}", headers=viewer_headers)
    create = client.post(
        "/api/v1/dataassets",
        headers=viewer_headers,
        json=asset_payload(workspace_id, "viewer-asset"),
    )
    bind = client.put(
        f"/api/v1/dataassets/{asset['id']}/bindings/development",
        headers=viewer_headers,
        json=binding_payload("development"),
    )

    assert read_asset.status_code == 200
    assert create.status_code == 403
    assert bind.status_code == 403


def test_successful_asset_writes_are_audited(client: TestClient, db_session: Session) -> None:
    workspace_id = create_workspace(client)
    asset = create_asset(client, workspace_id)
    binding = client.put(
        f"/api/v1/dataassets/{asset['id']}/bindings/test",
        headers=auth_headers(),
        json=binding_payload("test"),
    )
    assert binding.status_code == 200

    events = list(
        db_session.scalars(
            select(AuditEvent)
            .where(AuditEvent.action.like("data_asset.%"))
            .order_by(AuditEvent.id)
        ).all()
    )
    assert [(event.action, event.outcome) for event in events] == [
        ("data_asset.create", "success"),
        ("data_asset.binding.upsert", "success"),
    ]
    assert all(event.tenant_id == "tenant-a" for event in events)
    assert all(event.workspace_id == workspace_id for event in events)
    assert events[0].resource_id == str(asset["id"])
    assert events[1].resource_id == str(binding.json()["id"])


def test_two_tenant_data_asset_isolation(client: TestClient) -> None:
    workspace_a = create_workspace(client)
    workspace_b = create_workspace(client, "tenant-b", "tenant-b-retail")
    asset_a = create_asset(client, workspace_a)
    asset_b = create_asset(
        client, workspace_b, "tenant-b-orders", subject="tenant-b-admin"
    )
    client.put(
        f"/api/v1/dataassets/{asset_a['id']}/bindings/test",
        headers=auth_headers(),
        json=binding_payload("test"),
    )
    tenant_b_headers = auth_headers("tenant-b-admin")

    listed_b = client.get(
        f"/api/v1/dataassets?workspace_id={workspace_b}", headers=tenant_b_headers
    )
    cross_list = client.get(
        f"/api/v1/dataassets?workspace_id={workspace_a}", headers=tenant_b_headers
    )
    cross_get = client.get(
        f"/api/v1/dataassets/{asset_a['id']}", headers=tenant_b_headers
    )
    cross_bindings = client.get(
        f"/api/v1/dataassets/{asset_a['id']}/bindings", headers=tenant_b_headers
    )
    cross_write = client.put(
        f"/api/v1/dataassets/{asset_a['id']}/bindings/production",
        headers=tenant_b_headers,
        json=binding_payload("production"),
    )

    assert listed_b.status_code == 200
    assert [item["id"] for item in listed_b.json()] == [asset_b["id"]]
    assert cross_list.status_code == 403
    assert cross_get.status_code == 403
    assert cross_bindings.status_code == 403
    assert cross_write.status_code == 403


def test_same_tenant_cross_workspace_isolation(
    client: TestClient, db_session: Session
) -> None:
    workspace_one = create_workspace(client, workspace_key="retail-one")
    workspace_two = create_workspace(client, workspace_key="retail-two")
    create_asset(client, workspace_one, "workspace-one-orders")
    asset_two = create_asset(client, workspace_two, "workspace-two-orders")
    grant_workspace_role(
        db_session, "tenant-a-developer", workspace_one, Role.DEVELOPER
    )
    developer_headers = auth_headers("tenant-a-developer")

    own_workspace = client.get(
        f"/api/v1/dataassets?workspace_id={workspace_one}", headers=developer_headers
    )
    other_workspace = client.get(
        f"/api/v1/dataassets?workspace_id={workspace_two}", headers=developer_headers
    )
    other_asset = client.get(
        f"/api/v1/dataassets/{asset_two['id']}", headers=developer_headers
    )
    other_binding = client.put(
        f"/api/v1/dataassets/{asset_two['id']}/bindings/test",
        headers=developer_headers,
        json=binding_payload("test"),
    )

    assert own_workspace.status_code == 200
    assert [item["workspace_id"] for item in own_workspace.json()] == [workspace_one]
    assert other_workspace.status_code == 403
    assert other_asset.status_code == 403
    assert other_binding.status_code == 403


def test_inline_credential_fields_are_rejected_without_persisting_config(
    client: TestClient,
) -> None:
    workspace_id = create_workspace(client)
    payload = asset_payload(workspace_id)
    payload["config"] = {"nested": {"password": None}}

    asset_response = client.post(
        "/api/v1/dataassets", headers=auth_headers(), json=payload
    )
    assert asset_response.status_code == 422
    assert asset_response.json() == {
        "detail": "Inline credentials are not allowed; use secret_ref"
    }

    asset = create_asset(client, workspace_id)
    invalid_binding = binding_payload("test")
    invalid_binding["connection_config"] = {"nested": {"access_token": None}}
    binding_response = client.put(
        f"/api/v1/dataassets/{asset['id']}/bindings/test",
        headers=auth_headers(),
        json=invalid_binding,
    )
    assert binding_response.status_code == 422
    assert binding_response.json() == {
        "detail": "Inline credentials are not allowed; use secret_ref"
    }

    bindings = client.get(
        f"/api/v1/dataassets/{asset['id']}/bindings", headers=auth_headers()
    )
    assert bindings.status_code == 200
    assert bindings.json() == []
