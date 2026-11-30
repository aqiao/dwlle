from typing import Protocol, cast

import boto3  # type: ignore[import-untyped]


class SecretResolutionError(Exception):
    pass


class SecretProvider(Protocol):
    def get_secret(self, secret_ref: str) -> str: ...


class SecretsManagerClient(Protocol):
    def get_secret_value(self, *, SecretId: str) -> dict[str, object]: ...


class AwsSecretsManagerProvider:
    def __init__(self, client: SecretsManagerClient | None = None) -> None:
        self._client = client

    def get_secret(self, secret_ref: str) -> str:
        client = self._client
        if client is None:
            client = cast(SecretsManagerClient, boto3.client("secretsmanager"))
        try:
            response = client.get_secret_value(SecretId=secret_ref)
        except Exception as error:
            raise SecretResolutionError("Secret could not be resolved") from error
        secret = response.get("SecretString")
        if not isinstance(secret, str):
            raise SecretResolutionError("Secret does not contain a string value")
        return secret


def get_secret_provider() -> SecretProvider:
    return AwsSecretsManagerProvider()
