import re

_SECRET_PATTERN = re.compile(
    r"(?i)\b(password|passwd|pwd|token|secret|access[_-]?key|api[_-]?key)"
    r"(\s*[:=]\s*)([^\s,;&]+)"
)
_BEARER_PATTERN = re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]+")
_URL_CREDENTIAL_PATTERN = re.compile(r"(?i)([a-z][a-z0-9+.-]*://[^/\s:@]+:)[^@/\s]+(@)")


def redact_evidence(value: str) -> str:
    redacted = _URL_CREDENTIAL_PATTERN.sub(r"\1[REDACTED]\2", value)
    redacted = _BEARER_PATTERN.sub("Bearer [REDACTED]", redacted)
    redacted = _SECRET_PATTERN.sub(r"\1\2[REDACTED]", redacted)
    redacted = re.sub(r"\s+", " ", redacted).strip()
    return redacted[:500]
