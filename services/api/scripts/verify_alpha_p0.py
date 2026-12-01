import argparse
import json
import time
from typing import cast

from verify_live_closure import LiveVerification

JsonObject = dict[str, object]

TERMINAL_RUN_STATUSES = {"succeeded", "failed", "cancelled"}
ACTIVE_RUN_STATUSES = {"queued", "running"}
SCHEDULE = "0 0 6 * * ? *"
LOG_SENTINEL = "alpha-p0-do-not-emit-7f3c"
FAILING_SQL = f"SELECT CAST('password={LOG_SENTINEL}' AS INTEGER)"
SLOW_SQL = (
    "SELECT COUNT(*) FROM ("
    "SELECT a.id FROM UNNEST(SEQUENCE(1, 2000)) AS a(id) "
    "CROSS JOIN UNNEST(SEQUENCE(1, 2000)) AS b(id)"
    ") AS crossed"
)
RESULT_ROWS_SQL = "SELECT * FROM UNNEST(SEQUENCE(1, 3)) AS t(id)"
DEFAULT_SCAN_SQL = "SELECT SUM(id) FROM polaris.demo.events"


class VerificationError(RuntimeError):
    pass


def _object(value: object) -> JsonObject:
    if not isinstance(value, dict):
        raise VerificationError("API returned a non-object JSON response")
    return cast(JsonObject, value)


def _array(value: object) -> list[JsonObject]:
    if not isinstance(value, list) or any(not isinstance(item, dict) for item in value):
        raise VerificationError("API returned a non-object JSON array")
    return cast(list[JsonObject], value)


def _integer(value: object, field: str) -> int:
    if not isinstance(value, int) or isinstance(value, bool):
        raise VerificationError(f"API response has an invalid {field}")
    return value


def _string(value: object, field: str) -> str:
    if not isinstance(value, str):
        raise VerificationError(f"API response has an invalid {field}")
    return value


def _request(
    live: LiveVerification, method: str, path: str, payload: JsonObject | None = None
) -> JsonObject:
    return _object(live.request(method, path, payload))


def _request_array(live: LiveVerification, path: str) -> list[JsonObject]:
    return _array(live.request("GET", path))


def _expect_http_status(
    live: LiveVerification,
    method: str,
    path: str,
    expected_status: int,
    payload: JsonObject | None = None,
) -> None:
    try:
        live.request(method, path, payload)
    except RuntimeError as error:
        expected_prefix = f"{method} {path} returned HTTP {expected_status}:"
        if str(error).startswith(expected_prefix):
            return
        raise
    raise VerificationError(f"{method} {path} did not return HTTP {expected_status}")


def _get_or_create_asset(
    live: LiveVerification,
    workspace_id: int,
    asset_key: str,
    name: str,
    config: JsonObject,
) -> JsonObject:
    assets = _request_array(live, f"/dataassets?workspace_id={workspace_id}")
    existing = next((asset for asset in assets if asset.get("asset_key") == asset_key), None)
    if existing is not None:
        return existing
    return _request(
        live,
        "POST",
        "/dataassets",
        {
            "workspace_id": workspace_id,
            "asset_key": asset_key,
            "name": name,
            "asset_type": "datasource",
            "description": "T0084 Alpha P0 live verification",
            "owner": "alpha-admin",
            "tags": ["alpha", "p0-verification"],
            "config": config,
        },
    )


def _get_or_create_workflow(
    live: LiveVerification, workspace_id: int, workflow_key: str, name: str
) -> JsonObject:
    workflows = _request_array(live, f"/workflows?workspace_id={workspace_id}")
    existing = next(
        (workflow for workflow in workflows if workflow.get("workflow_key") == workflow_key),
        None,
    )
    if existing is not None:
        return existing
    return _request(
        live,
        "POST",
        "/workflows",
        {
            "workspace_id": workspace_id,
            "workflow_key": workflow_key,
            "name": name,
            "description": "T0084 Alpha P0 live verification",
            "environment": "development",
        },
    )


def _sql_definition(sql: str, name: str) -> JsonObject:
    return {
        "nodes": [
            {
                "id": "sql",
                "type": "trino_sql",
                "name": name,
                "config": {"sql": sql},
                "inputs": [],
                "outputs": [],
            }
        ],
        "edges": [],
    }


def _publish_sql(live: LiveVerification, workflow_id: int, sql: str, name: str) -> JsonObject:
    return _request(
        live,
        "POST",
        f"/workflows/{workflow_id}/publish",
        {"definition": _sql_definition(sql, name)},
    )


def _version_sql(version: JsonObject) -> str | None:
    definition = version.get("definition")
    if not isinstance(definition, dict):
        return None
    nodes = definition.get("nodes")
    if not isinstance(nodes, list) or len(nodes) != 1 or not isinstance(nodes[0], dict):
        return None
    config = nodes[0].get("config")
    if not isinstance(config, dict):
        return None
    sql = config.get("sql")
    return sql if isinstance(sql, str) else None


def _ensure_sql_version(
    live: LiveVerification, workflow_id: int, sql: str, name: str
) -> JsonObject:
    versions = _request_array(live, f"/workflows/{workflow_id}/versions")
    if versions and _version_sql(versions[0]) == sql:
        return versions[0]
    return _publish_sql(live, workflow_id, sql, name)


def _wait_terminal(
    live: LiveVerification,
    run: JsonObject,
    *,
    timeout_seconds: int,
    poll_interval_seconds: float,
) -> JsonObject:
    run_id = _integer(run.get("id"), "run id")
    deadline = time.monotonic() + timeout_seconds
    current = run
    while current.get("status") not in TERMINAL_RUN_STATUSES:
        if time.monotonic() >= deadline:
            raise VerificationError(f"Run {run_id} did not reach a terminal state in time")
        current = _request(live, "POST", f"/runs/{run_id}/sync", {})
        if current.get("status") not in TERMINAL_RUN_STATUSES:
            time.sleep(poll_interval_seconds)
    return current


def _drain_runs(
    live: LiveVerification,
    workspace_id: int,
    *,
    workflow_id: int | None = None,
    timeout_seconds: int,
    poll_interval_seconds: float,
) -> None:
    path = f"/runs?workspace_id={workspace_id}"
    if workflow_id is not None:
        path += f"&workflow_id={workflow_id}"
    runs = _request_array(live, path)
    for run in runs:
        if run.get("status") in ACTIVE_RUN_STATUSES:
            _wait_terminal(
                live,
                run,
                timeout_seconds=timeout_seconds,
                poll_interval_seconds=poll_interval_seconds,
            )
    remaining = _request_array(live, path)
    if any(run.get("status") in ACTIVE_RUN_STATUSES for run in remaining):
        raise VerificationError("Verification left an active run")


def _quota_values(quota: JsonObject) -> JsonObject:
    return {
        key: _integer(quota.get(key), key)
        for key in (
            "max_concurrent_runs",
            "query_timeout_seconds",
            "max_result_rows",
            "max_scan_bytes",
        )
    }


def verify_workflow_lifecycle(live: LiveVerification, workspace_id: int) -> JsonObject:
    workflow = _get_or_create_workflow(
        live, workspace_id, "alpha-p0-lifecycle", "Alpha P0 lifecycle verification"
    )
    workflow_id = _integer(workflow.get("id"), "workflow id")
    versions = _request_array(live, f"/workflows/{workflow_id}/versions")
    if not versions:
        _publish_sql(live, workflow_id, "SELECT 1 AS alpha_p0_value", "P0 version one")
        versions = _request_array(live, f"/workflows/{workflow_id}/versions")
    if len(versions) == 1:
        _publish_sql(live, workflow_id, "SELECT 2 AS alpha_p0_value", "P0 version two")
        versions = _request_array(live, f"/workflows/{workflow_id}/versions")

    latest = versions[0]
    target = versions[-1]
    latest_number = _integer(latest.get("version"), "latest workflow version")
    target_number = _integer(target.get("version"), "target workflow version")
    target_mapping = target.get("external_workflow_code")
    previous_version_count = len(versions)
    try:
        rolled_back = _request(
            live,
            "POST",
            f"/workflows/{workflow_id}/rollback",
            {"target_version": target_number},
        )
        rollback_number = _integer(rolled_back.get("version"), "rollback workflow version")
        rollback_mapping = rolled_back.get("external_workflow_code")
        if rollback_number != latest_number + 1:
            raise VerificationError("Rollback did not create the next workflow version")
        if rollback_mapping is None or rollback_mapping in {
            target_mapping,
            latest.get("external_workflow_code"),
        }:
            raise VerificationError("Rollback did not create a new DolphinScheduler mapping")
        if _version_sql(rolled_back) != _version_sql(target):
            raise VerificationError("Rollback definition differs from its historical version")

        updated_versions = _request_array(live, f"/workflows/{workflow_id}/versions")
        if len(updated_versions) != previous_version_count + 1:
            raise VerificationError("Rollback replaced history instead of appending a version")
        preserved = next(
            (version for version in updated_versions if version.get("version") == target_number),
            None,
        )
        if (
            preserved is None
            or preserved.get("external_workflow_code") != target_mapping
            or preserved.get("definition") != target.get("definition")
        ):
            raise VerificationError("Rollback modified the historical version or mapping")
        current = _request(live, "GET", f"/workflows/{workflow_id}")
        if current.get("current_version") != rollback_number:
            raise VerificationError("Workflow does not point at the rollback version")

        scheduled = _request(
            live,
            "PUT",
            f"/workflows/{workflow_id}/schedule",
            {"schedule": SCHEDULE},
        )
        if scheduled.get("schedule") != SCHEDULE:
            raise VerificationError("Workflow schedule was not enabled")
    finally:
        disabled = _request(
            live,
            "PUT",
            f"/workflows/{workflow_id}/schedule",
            {"schedule": "manual"},
        )
        if disabled.get("schedule") != "manual":
            raise VerificationError("Workflow schedule was not disabled")

    return {
        "workflow_id": workflow_id,
        "target_version": target_number,
        "rollback_version": rollback_number,
        "new_mapping": True,
        "history_preserved": True,
        "schedule": "manual",
    }


def verify_failed_retry_and_logs(
    live: LiveVerification,
    workspace_id: int,
    *,
    timeout_seconds: int,
    poll_interval_seconds: float,
) -> JsonObject:
    workflow = _get_or_create_workflow(
        live, workspace_id, "alpha-p0-failure-logs", "Alpha P0 failure and log verification"
    )
    workflow_id = _integer(workflow.get("id"), "workflow id")
    _ensure_sql_version(live, workflow_id, FAILING_SQL, "Controlled redaction failure")
    try:
        _drain_runs(
            live,
            workspace_id,
            workflow_id=workflow_id,
            timeout_seconds=timeout_seconds,
            poll_interval_seconds=poll_interval_seconds,
        )
        runs = _request_array(live, f"/runs?workspace_id={workspace_id}&workflow_id={workflow_id}")
        original = next((run for run in runs if run.get("status") == "failed"), None)
        if original is None:
            created = _request(live, "POST", f"/workflows/{workflow_id}/runs", {})
            original = _wait_terminal(
                live,
                created,
                timeout_seconds=timeout_seconds,
                poll_interval_seconds=poll_interval_seconds,
            )
        if original.get("status") != "failed":
            raise VerificationError("Controlled workflow did not fail")

        original_id = _integer(original.get("id"), "run id")
        original_attempt = _integer(original.get("attempt"), "run attempt")
        retried = _request(live, "POST", f"/runs/{original_id}/retry", {})
        retry_id = _integer(retried.get("id"), "retry run id")
        if retry_id == original_id:
            raise VerificationError("Retry overwrote the original run")
        if retried.get("trigger_type") != "retry":
            raise VerificationError("Retry trigger type is incorrect")
        retry_attempt = _integer(retried.get("attempt"), "retry attempt")
        if retry_attempt != original_attempt + 1 or retry_attempt < 2:
            raise VerificationError("Retry did not increment the run attempt")
        if retried.get("workflow_version_id") != original.get("workflow_version_id"):
            raise VerificationError("Retry did not reuse the original workflow version")
        retried = _wait_terminal(
            live,
            retried,
            timeout_seconds=timeout_seconds,
            poll_interval_seconds=poll_interval_seconds,
        )
        if retried.get("status") != "failed":
            raise VerificationError("Retried controlled workflow did not fail")

        logs = _request(live, "GET", f"/runs/{retry_id}/logs?limit=100")
        entries = logs.get("entries")
        if not isinstance(entries, list) or not entries:
            raise VerificationError("Controlled run returned no task logs")
        serialized_logs = json.dumps(logs, ensure_ascii=False)
        if LOG_SENTINEL in serialized_logs:
            raise VerificationError("Controlled log secret was not redacted")
        if "[REDACTED]" not in serialized_logs:
            raise VerificationError("Controlled logs did not prove redaction")
    finally:
        _drain_runs(
            live,
            workspace_id,
            workflow_id=workflow_id,
            timeout_seconds=timeout_seconds,
            poll_interval_seconds=poll_interval_seconds,
        )

    return {
        "workflow_id": workflow_id,
        "original_run_id": original_id,
        "retry_run_id": retry_id,
        "retry_attempt": retry_attempt,
        "same_workflow_version": True,
        "log_entries": len(entries),
        "logs_redacted": True,
    }


def verify_datasources(live: LiveVerification, workspace_id: int) -> JsonObject:
    trino_asset = _get_or_create_asset(
        live,
        workspace_id,
        "alpha-p0-trino-source",
        "Alpha P0 Trino DataSource",
        {"engine": "trino"},
    )
    trino_asset_id = _integer(trino_asset.get("id"), "DataSource asset id")
    _request(
        live,
        "PUT",
        f"/dataassets/{trino_asset_id}/bindings/development",
        {
            "secret_ref": "",
            "catalog": "",
            "database_name": "",
            "table_name": "",
            "connection_config": {},
        },
    )
    succeeded = _request(
        live,
        "POST",
        f"/dataassets/{trino_asset_id}/connection-test?environment=development",
        {},
    )
    if succeeded != {"status": "succeeded", "summary": "Trino connection succeeded"}:
        raise VerificationError("Real Trino DataSource connection test did not succeed")

    private_sentinel = "alpha-p0-private-connection-sentinel"
    unsupported_asset = _get_or_create_asset(
        live,
        workspace_id,
        "alpha-p0-unsupported-source",
        "Alpha P0 unsupported DataSource",
        {
            "engine": "mysql",
            "connection_string": f"mysql://private.invalid/{private_sentinel}",
        },
    )
    unsupported_asset_id = _integer(unsupported_asset.get("id"), "DataSource asset id")
    unsupported = _request(
        live,
        "POST",
        f"/dataassets/{unsupported_asset_id}/connection-test?environment=development",
        {},
    )
    if unsupported != {
        "status": "failed",
        "summary": "Unsupported DataSource engine; only trino is supported",
    }:
        raise VerificationError("Unsupported DataSource result was not the sanitized contract")
    if private_sentinel in json.dumps(unsupported):
        raise VerificationError("Unsupported DataSource result leaked connection details")
    return {
        "trino_asset_id": trino_asset_id,
        "trino_connection": "succeeded",
        "unsupported_asset_id": unsupported_asset_id,
        "unsupported_connection": "failed",
        "unsupported_result_sanitized": True,
    }


def _query(live: LiveVerification, workspace_id: int, sql: str, max_rows: int = 3) -> JsonObject:
    return _request(
        live,
        "POST",
        "/queries",
        {
            "workspace_id": workspace_id,
            "environment": "development",
            "sql": sql,
            "max_rows": max_rows,
        },
    )


def verify_quotas(
    live: LiveVerification,
    workspace_id: int,
    *,
    scan_sql: str,
    timeout_seconds: int,
    poll_interval_seconds: float,
) -> JsonObject:
    original_quota = _request(live, "GET", f"/workspaces/{workspace_id}/quota")
    original_values = _quota_values(original_quota)
    slow_workflow = _get_or_create_workflow(
        live, workspace_id, "alpha-p0-slow", "Alpha P0 slow concurrency verification"
    )
    slow_workflow_id = _integer(slow_workflow.get("id"), "workflow id")
    _ensure_sql_version(live, slow_workflow_id, SLOW_SQL, "Controlled slow query")
    _drain_runs(
        live,
        workspace_id,
        timeout_seconds=timeout_seconds,
        poll_interval_seconds=poll_interval_seconds,
    )
    restricted_values: JsonObject = {
        "max_concurrent_runs": 1,
        "query_timeout_seconds": 10,
        "max_result_rows": 1,
        "max_scan_bytes": 1,
    }
    try:
        updated = _request(live, "PUT", f"/workspaces/{workspace_id}/quota", restricted_values)
        if _quota_values(updated) != restricted_values:
            raise VerificationError("Admin quota update did not persist")
        reread = _request(live, "GET", f"/workspaces/{workspace_id}/quota")
        if _quota_values(reread) != restricted_values:
            raise VerificationError("Workspace quota readback differs from the update")

        limited = _query(live, workspace_id, RESULT_ROWS_SQL)
        if (
            limited.get("status") != "succeeded"
            or limited.get("row_count") != 1
            or limited.get("rows") != [[1]]
        ):
            raise VerificationError(f"Workspace query result limit was not enforced: {limited}")

        _request(
            live,
            "PUT",
            f"/workspaces/{workspace_id}/quota",
            {**restricted_values, "query_timeout_seconds": 1},
        )
        timed_out = _query(live, workspace_id, SLOW_SQL, max_rows=1)
        timeout_summary = _string(timed_out.get("error_summary"), "query error summary").lower()
        if timed_out.get("status") != "failed" or not any(
            marker in timeout_summary
            for marker in ("timeout", "timed out", "time limit", "exceeded_time_limit")
        ):
            raise VerificationError("Short workspace query timeout was not enforced")

        _request(
            live,
            "PUT",
            f"/workspaces/{workspace_id}/quota",
            {**restricted_values, "query_timeout_seconds": 10},
        )
        scan_limited = _query(live, workspace_id, scan_sql, max_rows=1)
        if (
            scan_limited.get("status") != "failed"
            or scan_limited.get("error_summary")
            != "Workspace scan byte quota exceeded after query execution"
            or scan_limited.get("rows") != []
        ):
            raise VerificationError(
                f"Post-query scan limit was not enforced with real scan stats: {scan_limited}"
            )

        first_run = _request(live, "POST", f"/workflows/{slow_workflow_id}/runs", {})
        first_run_id = _integer(first_run.get("id"), "run id")
        _expect_http_status(
            live,
            "POST",
            f"/workflows/{slow_workflow_id}/runs",
            429,
            {},
        )
        first_run = _wait_terminal(
            live,
            first_run,
            timeout_seconds=timeout_seconds,
            poll_interval_seconds=poll_interval_seconds,
        )
        if first_run.get("status") != "succeeded":
            raise VerificationError("Slow concurrency workflow did not succeed")
    finally:
        try:
            _drain_runs(
                live,
                workspace_id,
                timeout_seconds=timeout_seconds,
                poll_interval_seconds=poll_interval_seconds,
            )
        finally:
            restored = _request(live, "PUT", f"/workspaces/{workspace_id}/quota", original_values)
            if _quota_values(restored) != original_values:
                raise VerificationError("Workspace quota was not restored")

    return {
        "admin_update_and_readback": True,
        "result_row_limit": 1,
        "query_timeout_seconds": 1,
        "post_query_scan_limit_bytes": 1,
        "concurrent_run_status": 429,
        "slow_workflow_id": slow_workflow_id,
        "slow_run_id": first_run_id,
        "slow_run_status": first_run.get("status"),
        "all_runs_terminal": True,
        "quota_restored": True,
    }


def verify_tenant_b_admin_and_isolation(
    viewer: LiveVerification,
    *,
    tenant_a_workspace_id: int,
    tenant_a_asset_id: int,
    tenant_a_workflow_id: int,
    tenant_a_run_id: int,
) -> JsonObject:
    me = _request(viewer, "GET", "/auth/me")
    tenants = me.get("tenants")
    if not isinstance(tenants, list) or not any(
        isinstance(binding, dict)
        and binding.get("tenant_id") == "tenant-b"
        and binding.get("role") == "Admin"
        for binding in tenants
    ):
        raise VerificationError("Second OIDC user is not a pre-provisioned tenant-b Admin")

    workspaces = _request_array(viewer, "/workspaces")
    workspace = next(
        (item for item in workspaces if item.get("workspace_key") == "alpha-live-tenant-b"),
        None,
    )
    if workspace is None:
        workspace = _request(
            viewer,
            "POST",
            "/workspaces",
            {
                "tenant_id": "tenant-b",
                "workspace_key": "alpha-live-tenant-b",
                "name": "Alpha Live Tenant B Verification",
                "environment": "development",
            },
        )
    workspace_id = _integer(workspace.get("id"), "tenant-b workspace id")
    quota = _request(viewer, "GET", f"/workspaces/{workspace_id}/quota")
    updated = _request(
        viewer,
        "PUT",
        f"/workspaces/{workspace_id}/quota",
        _quota_values(quota),
    )
    if _quota_values(updated) != _quota_values(quota):
        raise VerificationError("tenant-b Admin quota update failed")

    denied_resources = {
        "workspace": f"/workspaces/{tenant_a_workspace_id}",
        "data_asset": f"/dataassets/{tenant_a_asset_id}",
        "workflow": f"/workflows/{tenant_a_workflow_id}",
        "run": f"/runs/{tenant_a_run_id}",
    }
    for path in denied_resources.values():
        _expect_http_status(viewer, "GET", path, 403)
    return {
        "status": "verified",
        "role": "Admin",
        "workspace_id": workspace_id,
        "admin_quota_update": True,
        "tenant_a_403": sorted(denied_resources),
    }


def run_alpha_p0(
    live: LiveVerification,
    *,
    viewer_token: str | None = None,
    scan_sql: str = DEFAULT_SCAN_SQL,
    timeout_seconds: int = 300,
    poll_interval_seconds: float = 2,
) -> JsonObject:
    workspace = live.get_or_create_workspace()
    workspace_id = _integer(workspace.get("id"), "workspace id")
    lifecycle = verify_workflow_lifecycle(live, workspace_id)
    failure = verify_failed_retry_and_logs(
        live,
        workspace_id,
        timeout_seconds=timeout_seconds,
        poll_interval_seconds=poll_interval_seconds,
    )
    datasources = verify_datasources(live, workspace_id)
    quotas = verify_quotas(
        live,
        workspace_id,
        scan_sql=scan_sql,
        timeout_seconds=timeout_seconds,
        poll_interval_seconds=poll_interval_seconds,
    )
    tenant_b: JsonObject = {"status": "skipped", "reason": "viewer token not supplied"}
    if viewer_token is not None:
        tenant_b = verify_tenant_b_admin_and_isolation(
            LiveVerification(live.base_url, viewer_token),
            tenant_a_workspace_id=workspace_id,
            tenant_a_asset_id=_integer(datasources["trino_asset_id"], "DataSource asset id"),
            tenant_a_workflow_id=_integer(lifecycle["workflow_id"], "workflow id"),
            tenant_a_run_id=_integer(failure["retry_run_id"], "retry run id"),
        )
    return {
        "status": "succeeded",
        "workspace_id": workspace_id,
        "workflow_lifecycle": lifecycle,
        "failed_run_retry_and_logs": failure,
        "datasource_connection_tests": datasources,
        "resource_guardrails": quotas,
        "tenant_b": tenant_b,
    }


def _positive_int(value: str) -> int:
    parsed = int(value)
    if parsed <= 0:
        raise argparse.ArgumentTypeError("value must be positive")
    return parsed


def _positive_float(value: str) -> float:
    parsed = float(value)
    if parsed <= 0:
        raise argparse.ArgumentTypeError("value must be positive")
    return parsed


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify Alpha P0 behavior against a live API")
    parser.add_argument("--base-url", default="http://127.0.0.1:18081")
    parser.add_argument("--token", required=True)
    parser.add_argument(
        "--viewer-token",
        help="Optional existing tenant-b Admin OIDC token; no users or roles are provisioned",
    )
    parser.add_argument("--scan-sql", default=DEFAULT_SCAN_SQL)
    parser.add_argument("--run-timeout-seconds", type=_positive_int, default=300)
    parser.add_argument("--poll-interval-seconds", type=_positive_float, default=2)
    args = parser.parse_args()
    try:
        result = run_alpha_p0(
            LiveVerification(args.base_url, args.token),
            viewer_token=args.viewer_token,
            scan_sql=args.scan_sql,
            timeout_seconds=args.run_timeout_seconds,
            poll_interval_seconds=args.poll_interval_seconds,
        )
    except VerificationError as error:
        print(json.dumps({"status": "failed", "error": str(error)}, ensure_ascii=False))
        return 1
    except Exception as error:
        failure = {
            "status": "failed",
            "error": f"Live API verification failed ({type(error).__name__}); inspect API logs",
        }
        print(json.dumps(failure, ensure_ascii=False))
        return 1
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
