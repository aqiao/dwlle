from collections.abc import Generator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.clients.bedrock import get_model_provider
from app.clients.dolphinscheduler import (
    DSRunSnapshot,
    DSTaskLog,
    DSWorkflowDefinition,
    get_dolphinscheduler_client,
)
from app.config import settings
from app.db import Base, get_db
from app.main import create_app
from app.models.identity import Role, RoleBinding, User
from app.services.dolphinscheduler_compiler import (
    DolphinSchedulerCompiler,
    get_dolphinscheduler_compiler,
)

PRIVATE_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
PUBLIC_KEY = PRIVATE_KEY.public_key()


def make_token(subject: str = "tenant-a-admin", **claims: object) -> str:
    now = datetime.now(UTC)
    payload = {
        "iss": settings.oidc_issuer,
        "sub": subject,
        "aud": settings.oidc_audience,
        "iat": now,
        "exp": now + timedelta(hours=1),
        "email": f"{subject}@example.com",
        "name": subject,
        **claims,
    }
    return jwt.encode(payload, PRIVATE_KEY, algorithm="RS256", headers={"kid": "test-key"})


def auth_headers(subject: str = "tenant-a-admin", **claims: object) -> dict[str, str]:
    return {"Authorization": f"Bearer {make_token(subject, **claims)}"}


@pytest.fixture()
def session_local(tmp_path: Path) -> Generator[sessionmaker[Session], None, None]:
    engine = create_engine(f"sqlite:///{tmp_path / 'test.db'}")
    local = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    Base.metadata.create_all(bind=engine)
    with local() as db:
        for tenant_id in ("tenant-a", "tenant-b"):
            subject = f"{tenant_id}-admin"
            user = User(
                issuer=settings.oidc_issuer,
                subject=subject,
                email=f"{subject}@example.com",
                display_name=subject,
            )
            db.add(user)
            db.flush()
            db.add(
                RoleBinding(
                    user_id=user.id,
                    tenant_id=tenant_id,
                    role=Role.ADMIN.value,
                )
            )
        for subject in ("tenant-a-developer", "tenant-a-viewer", "outsider"):
            db.add(
                User(
                    issuer=settings.oidc_issuer,
                    subject=subject,
                    email=f"{subject}@example.com",
                    display_name=subject,
                )
            )
        db.commit()
    yield local
    Base.metadata.drop_all(bind=engine)
    engine.dispose()


@pytest.fixture()
def db_session(session_local: sessionmaker[Session]) -> Generator[Session, None, None]:
    with session_local() as db:
        yield db


class FakeDolphinScheduler:
    def __init__(self) -> None:
        self.definitions: dict[int, DSWorkflowDefinition] = {}
        self.run_workflows: dict[str, int] = {}
        self.snapshots: dict[str, DSRunSnapshot] = {}
        self.schedules: dict[int, str] = {}
        self.logs: dict[str, list[DSTaskLog]] = {}

    def create_workflow(self, definition: DSWorkflowDefinition) -> int:
        code = 1000 + len(self.definitions) + 1
        self.definitions[code] = definition
        return code

    def start_workflow(self, workflow_code: int) -> str:
        run_id = str(len(self.run_workflows) + 1)
        self.run_workflows[run_id] = workflow_code
        return run_id

    def set_workflow_schedule(self, workflow_code: int, schedule: str) -> None:
        self.schedules[workflow_code] = schedule

    def get_workflow_run(self, external_run_id: str) -> DSRunSnapshot:
        if external_run_id in self.snapshots:
            return self.snapshots[external_run_id]
        return DSRunSnapshot(
            external_run_id=external_run_id,
            external_workflow_code=self.run_workflows[external_run_id],
            status="running",
            started_at=datetime.now(UTC),
            finished_at=None,
            error_summary="",
        )

    def get_task_logs(self, external_run_id: str, limit: int = 100) -> list[DSTaskLog]:
        return self.logs.get(external_run_id, [])[:limit]


@pytest.fixture()
def ds_client() -> FakeDolphinScheduler:
    return FakeDolphinScheduler()


@pytest.fixture()
def client(
    session_local: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    ds_client: FakeDolphinScheduler,
) -> Generator[TestClient, None, None]:
    def signing_key(_self: jwt.PyJWKClient, _token: str) -> SimpleNamespace:
        return SimpleNamespace(key=PUBLIC_KEY)

    monkeypatch.setattr(jwt.PyJWKClient, "get_signing_key_from_jwt", signing_key)

    def override_get_db() -> Generator[Session, None, None]:
        with session_local() as db:
            yield db

    app = create_app(run_migrations=False)
    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_dolphinscheduler_client] = lambda: ds_client
    app.dependency_overrides[get_dolphinscheduler_compiler] = lambda: DolphinSchedulerCompiler(1)
    app.dependency_overrides[get_model_provider] = lambda: None
    with TestClient(app) as test_client:
        yield test_client
