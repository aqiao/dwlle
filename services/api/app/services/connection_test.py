import json

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.models.data_asset import DataAsset, DataAssetBinding
from app.schemas.data_asset import ConnectionTestRead
from app.services.secrets import SecretProvider, SecretResolutionError
from app.services.trino import TrinoClient, TrinoError


class ConnectionTestService:
    def __init__(self, db: Session, secret_provider: SecretProvider) -> None:
        self.db = db
        self.secret_provider = secret_provider

    def test(self, asset: DataAsset, environment: str) -> ConnectionTestRead:
        if asset.asset_type != "datasource":
            return ConnectionTestRead(
                status="failed", summary="Connection tests require a DataSource asset"
            )
        engine = asset.config.get("engine", "trino")
        if engine != "trino":
            return ConnectionTestRead(
                status="failed", summary="Unsupported DataSource engine; only trino is supported"
            )
        binding = self.db.scalar(
            select(DataAssetBinding).where(
                DataAssetBinding.asset_id == asset.id,
                DataAssetBinding.environment == environment,
            )
        )
        if binding is None:
            return ConnectionTestRead(
                status="failed",
                summary=f"DataSource has no binding for {environment}",
            )
        try:
            username, password = self._credentials(binding.secret_ref)
            client = TrinoClient(
                self._base_url(binding.connection_config),
                user=username
                or self._string_config(binding.connection_config, "user")
                or settings.trino_user,
                password=password,
                catalog=self._string_config(binding.connection_config, "catalog")
                or settings.trino_catalog,
                schema=self._string_config(binding.connection_config, "schema")
                or settings.trino_schema,
            )
            client.execute(
                "SELECT 1",
                max_rows=1,
                timeout_seconds=min(settings.trino_timeout_seconds, 10),
                workspace_id=asset.workspace_id,
                environment=environment,
            )
        except (SecretResolutionError, TrinoError, ValueError):
            return ConnectionTestRead(
                status="failed", summary="Trino connection test failed"
            )
        return ConnectionTestRead(status="succeeded", summary="Trino connection succeeded")

    def _credentials(self, secret_ref: str) -> tuple[str | None, str | None]:
        if not secret_ref:
            return None, None
        raw_secret = self.secret_provider.get_secret(secret_ref)
        try:
            secret = json.loads(raw_secret)
        except json.JSONDecodeError as error:
            raise ValueError("Invalid secret format") from error
        if not isinstance(secret, dict):
            raise ValueError("Invalid secret format")
        username = secret.get("username")
        password = secret.get("password")
        if not isinstance(username, str) or not isinstance(password, str):
            raise ValueError("Invalid secret format")
        return username, password

    def _base_url(self, config: dict[str, object]) -> str:
        base_url = self._string_config(config, "base_url")
        if base_url:
            return base_url
        host = self._string_config(config, "host")
        if not host:
            return settings.trino_base_url
        scheme = self._string_config(config, "scheme") or "http"
        port = config.get("port", 8080)
        if scheme not in ("http", "https") or not isinstance(port, int) or not 1 <= port <= 65535:
            raise ValueError("Invalid Trino connection configuration")
        return f"{scheme}://{host}:{port}"

    @staticmethod
    def _string_config(config: dict[str, object], key: str) -> str | None:
        value = config.get(key)
        return value if isinstance(value, str) and value else None
