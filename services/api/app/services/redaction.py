import re

_SECRET_PATTERN = re.compile(
    r"(?i)([\"']?\b(?:password|passwd|pwd|token|secret|access[_-]?key|api[_-]?key)"
    r"\b[\"']?\s*[:=]\s*[\"']?)([^\s,;&\"']+)"
)
_BEARER_PATTERN = re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]+")
_URL_CREDENTIAL_PATTERN = re.compile(r"(?i)([a-z][a-z0-9+.-]*://[^/\s:@]+:)[^@/\s]+(@)")
_AWS_ACCESS_KEY_PATTERN = re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b")


def redact_text(value: str, max_length: int = 4000) -> str:
    redacted = _URL_CREDENTIAL_PATTERN.sub(r"\1[REDACTED]\2", value)
    redacted = _BEARER_PATTERN.sub("Bearer [REDACTED]", redacted)
    redacted = _AWS_ACCESS_KEY_PATTERN.sub("[REDACTED]", redacted)
    redacted = _SECRET_PATTERN.sub(r"\1[REDACTED]", redacted)
    return redacted.strip()[:max_length]


def redact_evidence(value: str) -> str:
    return re.sub(r"\s+", " ", redact_text(value, 500)).strip()


def redact_log(value: str) -> str:
    return redact_text(value, 4000)
