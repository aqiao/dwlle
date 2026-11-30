import json
import urllib.error
import urllib.request
from typing import Self

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.data_asset import DataAsset
from app.models.identity import AuditEvent
from app.services.secrets import get_secret_provider
from tests.conftest import auth_headers
from tests.test_data_assets import binding_payload, create_asset, create_workspace


class FakeSecretProvider:
    def __init__(self) -> None:
        self.calls: list[str] = []

    def get_secret(self, secret_ref: str) -> str:
        self.calls.append(secret_ref)
        return json.dumps({"username": "trino-user", "password": "plaintext-secret"})


class FakeResponse:
    def __init__(self, payload: dict[str, object]) -> None:
        self.payload = payload

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *args: object) -> None:
        return None

    def read(self) -> bytes:
        return json.dumps(self.payload).encode("utf-8")


def create_datasource(client: TestClient, workspace_id: int) -> dict[str, object]:
    asset = create_asset(client, workspace_id, "orders-source", "datasource")
    binding = binding_payload("development")
    binding["connection_config"] = {"base_url": "http://trino.test", "catalog": "iceberg"}
    response = client.put(
        f"/api/v1/dataassets/{asset['id']}/bindings/development",
        headers=auth_headers(),
        json=binding,
    )
    assert response.status_code == 200
    return asset


def test_trino_connection_test_uses_secret_without_exposing_it(
    client: TestClient,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace_id = create_workspace(client)
    asset = create_datasource(client, workspace_id)
    secrets = FakeSecretProvider()
    client.app.dependency_overrides[get_secret_provider] = lambda: secrets
    requests: list[urllib.request.Request] = []

    def urlopen(request: urllib.request.Request, timeout: float) -> FakeResponse:
        requests.append(request)
        return FakeResponse({"id": "probe-1", "columns": [], "data": [[1]]})

    monkeypatch.setattr("app.services.trino.urllib.request.urlopen", urlopen)
    response = client.post(
        f"/api/v1/dataassets/{asset['id']}/connection-test?environment=development",
        headers=auth_headers(),
    )

    assert response.status_code == 200
    assert response.json() == {"status": "succeeded", "summary": "Trino connection succeeded"}
    assert secrets.calls == ["dwlle/development/orders"]
    assert requests[0].get_header("Authorization") is not None
    assert "plaintext-secret" not in response.text
    audits = list(
        db_session.scalars(
            select(AuditEvent).where(AuditEvent.action == "data_asset.connection_test")
        ).all()
    )
    assert len(audits) == 1
    assert audits[0].outcome == "success"
    assert "plaintext-secret" not in str(audits[0].__dict__)


def test_connection_failures_and_unsupported_engines_are_safe_and_explicit(
    client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    workspace_id = create_workspace(client)
    asset = create_datasource(client, workspace_id)
    secrets = FakeSecretProvider()
    client.app.dependency_overrides[get_secret_provider] = lambda: secrets

    def urlopen(_request: urllib.request.Request, timeout: float) -> FakeResponse:
        raise urllib.error.URLError("plaintext-secret and private-host")

    monkeypatch.setattr("app.services.trino.urllib.request.urlopen", urlopen)
    failed = client.post(
        f"/api/v1/dataassets/{asset['id']}/connection-test", headers=auth_headers()
    )
    assert failed.status_code == 200
    assert failed.json() == {"status": "failed", "summary": "Trino connection test failed"}
    assert "plaintext-secret" not in failed.text
    assert "private-host" not in failed.text

    unsupported_asset = create_asset(client, workspace_id, "mysql-source", "datasource")
    stored = db_session.get(DataAsset, unsupported_asset["id"])
    assert stored is not None
    stored.config = {"engine": "mysql"}
    db_session.commit()
    unsupported = client.post(
        f"/api/v1/dataassets/{unsupported_asset['id']}/connection-test",
        headers=auth_headers(),
    )
    assert unsupported.status_code == 200
    assert unsupported.json() == {
        "status": "failed",
        "summary": "Unsupported DataSource engine; only trino is supported",
    }


def test_connection_test_requires_workspace_access(client: TestClient) -> None:
    workspace_id = create_workspace(client)
    asset = create_datasource(client, workspace_id)

    response = client.post(
        f"/api/v1/dataassets/{asset['id']}/connection-test",
        headers=auth_headers("tenant-b-admin"),
    )

    assert response.status_code == 403
