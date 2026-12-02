import base64
import json
import math
import urllib.error
import urllib.request
from time import monotonic
from typing import Any, Protocol, cast
from uuid import uuid4

from app.models.query import QueryColumn, TrinoResult
from app.services.query_validation import validate_interactive_sql


class TrinoError(Exception):
    pass


class TrinoUnavailableError(TrinoError):
    pass


class TrinoTimeoutError(TrinoError):
    pass


class TrinoQueryError(TrinoError):
    pass


class TrinoProtocolError(TrinoError):
    pass


class TrinoScanLimitError(TrinoError):
    pass


class TrinoClientProtocol(Protocol):
    def execute(
        self,
        sql: str,
        *,
        max_rows: int,
        timeout_seconds: float,
        workspace_id: int,
        environment: str,
    ) -> TrinoResult: ...


class TrinoReadOnlyClient:
    def __init__(self, client: TrinoClientProtocol) -> None:
        self.client = client

    def execute(
        self,
        sql: str,
        *,
        max_rows: int,
        timeout_seconds: float,
        workspace_id: int,
        environment: str,
    ) -> TrinoResult:
        validate_interactive_sql(sql)
        return self.client.execute(
            sql,
            max_rows=max_rows,
            timeout_seconds=timeout_seconds,
            workspace_id=workspace_id,
            environment=environment,
        )


class TrinoClient:
    def __init__(
        self,
        base_url: str,
        *,
        user: str = "dwlle",
        password: str | None = None,
        catalog: str | None = None,
        schema: str | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.user = user
        self.password = password
        self.catalog = catalog
        self.schema = schema

    def execute(
        self,
        sql: str,
        *,
        max_rows: int,
        timeout_seconds: float,
        workspace_id: int,
        environment: str,
    ) -> TrinoResult:
        if not self.base_url:
            raise TrinoUnavailableError("Trino is not configured")
        deadline = monotonic() + timeout_seconds
        headers = self._headers(timeout_seconds, workspace_id, environment)
        payload = self._request(
            f"{self.base_url}/v1/statement",
            method="POST",
            body=sql,
            headers=headers,
            deadline=deadline,
        )
        query_id = f"local-{uuid4()}"
        columns: list[QueryColumn] = []
        rows: list[list[object]] = []
        scan_bytes: int | None = None

        while True:
            if monotonic() > deadline:
                raise TrinoTimeoutError("Trino query exceeded its execution timeout")
            self._raise_for_query_error(payload)
            reported_scan_bytes = self._scan_bytes(payload.get("stats"))
            if reported_scan_bytes is not None:
                scan_bytes = reported_scan_bytes
            raw_id = payload.get("id")
            if isinstance(raw_id, str) and raw_id:
                query_id = raw_id
            if not columns:
                columns = self._columns(payload.get("columns"))
            raw_data = payload.get("data", [])
            if isinstance(raw_data, list):
                for raw_row in raw_data:
                    if not isinstance(raw_row, list):
                        raise TrinoProtocolError("Trino returned an invalid result row")
                    if len(rows) >= max_rows:
                        break
                    rows.append(list(raw_row))

            next_uri = payload.get("nextUri")
            if next_uri is None:
                return TrinoResult(
                    query_id=query_id, columns=columns, rows=rows, scan_bytes=scan_bytes
                )
            if not isinstance(next_uri, str) or not next_uri:
                raise TrinoProtocolError("Trino returned an invalid nextUri")
            if len(rows) >= max_rows:
                self._cancel(next_uri, headers, deadline)
                return TrinoResult(
                    query_id=query_id, columns=columns, rows=rows, scan_bytes=scan_bytes
                )
            payload = self._request(
                next_uri, method="GET", headers=headers, deadline=deadline
            )

    def _headers(
        self, timeout_seconds: float, workspace_id: int, environment: str
    ) -> dict[str, str]:
        headers = {
            "Content-Type": "text/plain; charset=utf-8",
            "X-Trino-Source": "dwlle",
            "X-Trino-User": self.user,
            "X-Trino-Statement-Timeout": f"{max(1, math.ceil(timeout_seconds))}s",
            "X-Trino-Client-Tags": f"workspace={workspace_id},environment={environment}",
        }
        if self.password is not None:
            credentials = base64.b64encode(
                f"{self.user}:{self.password}".encode()
            ).decode("ascii")
            headers["Authorization"] = f"Basic {credentials}"
        if self.catalog:
            headers["X-Trino-Catalog"] = self.catalog
        if self.schema:
            headers["X-Trino-Schema"] = self.schema
        return headers

    def _request(
        self,
        url: str,
        *,
        method: str,
        headers: dict[str, str],
        deadline: float,
        body: str | None = None,
    ) -> dict[str, Any]:
        remaining = deadline - monotonic()
        if remaining <= 0:
            raise TrinoTimeoutError("Trino query exceeded its execution timeout")
        request = urllib.request.Request(
            url,
            data=body.encode("utf-8") if body is not None else None,
            headers=headers,
            method=method,
        )
        try:
            with urllib.request.urlopen(request, timeout=remaining) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except TimeoutError as error:
            raise TrinoTimeoutError("Trino query exceeded its execution timeout") from error
        except urllib.error.HTTPError as error:
            raise TrinoUnavailableError(
                f"Trino request failed with HTTP {error.code}"
            ) from error
        except (urllib.error.URLError, OSError) as error:
            raise TrinoUnavailableError("Trino is unavailable") from error
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise TrinoProtocolError("Trino returned an invalid response") from error
        if not isinstance(payload, dict):
            raise TrinoProtocolError("Trino returned an invalid response")
        return cast(dict[str, Any], payload)

    @staticmethod
    def _scan_bytes(raw_stats: object) -> int | None:
        if not isinstance(raw_stats, dict):
            return None
        for key in ("physicalInputBytes", "processedInputBytes"):
            value = raw_stats.get(key)
            if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
                return value
        return None

    @staticmethod
    def _columns(raw_columns: object) -> list[QueryColumn]:
        if not isinstance(raw_columns, list):
            return []
        columns: list[QueryColumn] = []
        for raw_column in raw_columns:
            if not isinstance(raw_column, dict):
                raise TrinoProtocolError("Trino returned an invalid column definition")
            name = raw_column.get("name")
            column_type = raw_column.get("type", "unknown")
            if not isinstance(name, str) or not isinstance(column_type, str):
                raise TrinoProtocolError("Trino returned an invalid column definition")
            columns.append(QueryColumn(name=name, type=column_type))
        return columns

    @staticmethod
    def _raise_for_query_error(payload: dict[str, Any]) -> None:
        error = payload.get("error")
        if not isinstance(error, dict):
            return
        name = error.get("errorName", "TRINO_ERROR")
        code = error.get("errorCode")
        safe_name = name if isinstance(name, str) else "TRINO_ERROR"
        safe_code = str(code) if isinstance(code, int) else "unknown"
        raise TrinoQueryError(f"Trino query failed: {safe_name} (code {safe_code})")

    @staticmethod
    def _cancel(url: str, headers: dict[str, str], deadline: float) -> None:
        remaining = deadline - monotonic()
        if remaining <= 0:
            return
        request = urllib.request.Request(url, headers=headers, method="DELETE")
        try:
            with urllib.request.urlopen(request, timeout=remaining) as response:
                response.read()
        except (TimeoutError, urllib.error.URLError, OSError):
            return
