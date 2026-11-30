import pytest

from app.services.secrets import AwsSecretsManagerProvider, SecretResolutionError


class FakeSecretsManagerClient:
    def __init__(self, response: dict[str, object] | None = None) -> None:
        self.response = response or {"SecretString": "resolved-value"}
        self.references: list[str] = []

    def get_secret_value(self, *, SecretId: str) -> dict[str, object]:
        self.references.append(SecretId)
        if isinstance(self.response.get("error"), Exception):
            raise self.response["error"]
        return self.response


def test_aws_provider_only_requests_the_referenced_secret() -> None:
    client = FakeSecretsManagerClient()
    provider = AwsSecretsManagerProvider(client)

    assert provider.get_secret("dwlle/development/orders") == "resolved-value"
    assert client.references == ["dwlle/development/orders"]


def test_aws_provider_sanitizes_client_and_binary_secret_errors() -> None:
    failing_client = FakeSecretsManagerClient({"error": RuntimeError("plaintext-secret")})
    with pytest.raises(SecretResolutionError) as resolution_error:
        AwsSecretsManagerProvider(failing_client).get_secret("secret-reference")
    assert str(resolution_error.value) == "Secret could not be resolved"
    assert "plaintext-secret" not in str(resolution_error.value)

    binary_client = FakeSecretsManagerClient({"SecretBinary": b"plaintext-secret"})
    with pytest.raises(SecretResolutionError, match="string value"):
        AwsSecretsManagerProvider(binary_client).get_secret("secret-reference")
