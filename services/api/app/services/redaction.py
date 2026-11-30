import re

_SECRET_KEY = (
    r"(?:password|passwd|pwd|token|secret|secret[_-]?key|"
    r"(?:aws[_-]?)?secret[_-]?access[_-]?key|"
    r"(?:aws[_-]?)?access[_-]?key(?:[_-]?id)?|api[_-]?key)"
)
_QUOTED_SECRET_PATTERN = re.compile(
    rf"(?i)([\"']?\b{_SECRET_KEY}\b[\"']?\s*[:=]\s*)([\"'])([^\r\n]*?)\2"
)
_SECRET_PATTERN = re.compile(
    rf"(?i)([\"']?\b{_SECRET_KEY}\b[\"']?\s*[:=]\s*)([^\s,;&\"']+)"
)
_BEARER_PATTERN = re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]+")
_AUTHORIZATION_PATTERN = re.compile(
    r"(?i)(\bAuthorization\s*:\s*)(?:Basic|Digest|Token)\s+[^\s,;&]+"
)
_URL_CREDENTIAL_PATTERN = re.compile(r"(?i)([a-z][a-z0-9+.-]*://[^/\s:@]+:)[^@/\s]+(@)")
_AWS_ACCESS_KEY_PATTERN = re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b")
_PRIVATE_KEY_PATTERN = re.compile(
    r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----.*?"
    r"-----END (?:RSA |EC |OPENSSH )?PRIVATE KEY-----",
    re.DOTALL,
)


def redact_text(value: str, max_length: int = 4000) -> str:
    redacted = _PRIVATE_KEY_PATTERN.sub("[REDACTED PRIVATE KEY]", value)
    redacted = _URL_CREDENTIAL_PATTERN.sub(r"\1[REDACTED]\2", redacted)
    redacted = _AUTHORIZATION_PATTERN.sub(r"\1[REDACTED]", redacted)
    redacted = _BEARER_PATTERN.sub("Bearer [REDACTED]", redacted)
    redacted = _AWS_ACCESS_KEY_PATTERN.sub("[REDACTED]", redacted)
    redacted = _QUOTED_SECRET_PATTERN.sub(r"\1\2[REDACTED]\2", redacted)
    redacted = _SECRET_PATTERN.sub(r"\1[REDACTED]", redacted)
    return redacted.strip()[:max_length]


def redact_object(value: object, max_length: int = 2000) -> object:
    if isinstance(value, str):
        return redact_text(value, max_length)
    if isinstance(value, list):
        return [redact_object(item, max_length) for item in value]
    if isinstance(value, dict):
        return {
            str(key): (
                "[REDACTED]"
                if _is_secret_key(str(key))
                else redact_object(item, max_length)
            )
            for key, item in value.items()
        }
    return value


def redact_mapping(value: dict[str, object], max_length: int = 2000) -> dict[str, object]:
    return {
        key: "[REDACTED]" if _is_secret_key(key) else redact_object(item, max_length)
        for key, item in value.items()
    }


def _is_secret_key(key: str) -> bool:
    normalized = key.lower().replace("-", "_")
    compact = normalized.replace("_", "")
    return any(
        marker in compact
        for marker in ("password", "passwd", "pwd", "token", "secret", "accesskey", "apikey")
    )


def redact_evidence(value: str) -> str:
    return re.sub(r"\s+", " ", redact_text(value, 500)).strip()


def redact_log(value: str) -> str:
    return redact_text(value, 4000)
