from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1.alerts import router as alerts_router
from app.api.v1.auth import router as auth_router
from app.api.v1.data_assets import router as data_assets_router
from app.api.v1.queries import router as queries_router
from app.api.v1.runs import router as runs_router
from app.api.v1.scenarios import router as scenarios_router
from app.api.v1.workflows import router as workflows_router
from app.api.v1.workflows import template_router as workflow_templates_router
from app.api.v1.workspaces import router as workspaces_router
from app.config import settings
from app.db import init_db
from app.services.query import QueryService
from app.services.trino import TrinoClient, TrinoReadOnlyClient


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    init_db()
    yield


def create_app(run_migrations: bool = True) -> FastAPI:
    app = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        lifespan=lifespan if run_migrations else None,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins.split(","),
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    trino_client = TrinoClient(
        settings.trino_base_url,
        user=settings.trino_user,
        catalog=settings.trino_catalog,
        schema=settings.trino_schema,
    )
    app.state.trino_read_client = TrinoReadOnlyClient(trino_client)
    app.state.query_service = QueryService(
        trino_client,
        timeout_seconds=settings.trino_timeout_seconds,
    )
    app.include_router(auth_router, prefix=settings.api_v1_prefix)
    app.include_router(workspaces_router, prefix=settings.api_v1_prefix)
    app.include_router(data_assets_router, prefix=settings.api_v1_prefix)
    app.include_router(scenarios_router, prefix=settings.api_v1_prefix)
    app.include_router(workflows_router, prefix=settings.api_v1_prefix)
    app.include_router(workflow_templates_router, prefix=settings.api_v1_prefix)
    app.include_router(runs_router, prefix=settings.api_v1_prefix)
    app.include_router(queries_router, prefix=settings.api_v1_prefix)
    app.include_router(alerts_router, prefix=settings.api_v1_prefix)

    @app.get("/health", tags=["system"])
    def health() -> dict[str, str]:
        return {"status": "ok", "version": settings.app_version}

    return app


app = create_app()
