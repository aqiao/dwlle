from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="DWLLE_")

    app_name: str = "dwlle Control Plane"
    app_version: str = "0.1.0"
    app_env: str = "development"
    database_url: str = "postgresql+psycopg://aqiao@127.0.0.1:5432/dwlle"
    api_v1_prefix: str = "/api/v1"
    cors_origins: str = "http://127.0.0.1:5173,http://localhost:5173"
    oidc_issuer: str = "http://127.0.0.1:8080/realms/dwlle"
    oidc_audience: str = "dwlle-api"
    oidc_jwks_url: str | None = None
    oidc_algorithms: str = "RS256"
    ds_base_url: str = ""
    ds_project_code: int = 0
    ds_token: str = ""
    ds_timeout_seconds: float = 10.0
    ds_tenant_code: str = "default"
    ds_trino_datasource_id: int = 0
    trino_base_url: str = ""
    trino_user: str = "dwlle"
    trino_catalog: str | None = None
    trino_schema: str | None = None
    trino_timeout_seconds: float = Field(default=30, gt=0, le=300)
    model_provider: str = "rule"
    bedrock_region: str = ""
    bedrock_model_id: str = "anthropic.claude-sonnet-5-5"
    bedrock_timeout_seconds: float = Field(default=15, gt=0, le=60)
    kubernetes_metrics_url: str = ""
    kubernetes_metrics_token: str = ""
    kubernetes_metrics_timeout_seconds: float = Field(default=5, gt=0, le=60)
    kubernetes_metrics_verify_tls: bool = True
    kubernetes_pods_url: str = ""

    @property
    def oidc_algorithm_list(self) -> list[str]:
        return [item.strip() for item in self.oidc_algorithms.split(",") if item.strip()]


settings = Settings()
