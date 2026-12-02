import argparse
import json
import re
import time
from datetime import UTC, datetime
from typing import cast

from verify_live_closure import LiveVerification

_IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _verify_rule(
    live: LiveVerification,
    workspace_id: int,
    rule: str,
    catalog: str,
    schema: str,
    table: str,
) -> dict[str, object]:
    if any(not _IDENTIFIER.fullmatch(part) for part in (catalog, schema, table)):
        raise ValueError("CTAS target must use simple SQL identifiers")
    asset_key = table.replace("_", "-")[:50]
    asset = cast(
        dict[str, object],
        live.request(
            "POST",
            "/dataassets",
            {
                "workspace_id": workspace_id,
                "asset_key": asset_key,
                "name": f"Quality verification {table}",
                "asset_type": "dataset",
                "description": f"Live {rule} quality failure verification",
                "config": {"format": "iceberg"},
            },
        ),
    )
    asset_id = int(asset["id"])
    live.request(
        "PUT",
        f"/dataassets/{asset_id}/bindings/development",
        {
            "catalog": catalog,
            "database_name": schema,
            "table_name": table,
            "connection_config": {},
        },
    )
    workflow = cast(
        dict[str, object],
        live.request(
            "POST",
            "/workflows",
            {
                "workspace_id": workspace_id,
                "workflow_key": asset_key,
                "name": f"Quality {rule} {table}",
                "environment": "development",
            },
        ),
    )
    workflow_id = int(workflow["id"])
    source_sql = {
        "unique": "SELECT 1 AS id UNION ALL SELECT 1 AS id",
        "row_count": "SELECT 1 AS id",
        "freshness": "SELECT TIMESTAMP '2000-01-01 00:00:00' AS event_time",
    }[rule]
    quality_config: dict[str, object] = {
        "rule": rule,
        "dataset_asset_id": asset_id,
    }
    if rule == "unique":
        quality_config["column"] = "id"
    elif rule == "row_count":
        quality_config["threshold"] = 2
    elif rule == "freshness":
        quality_config["column"] = "event_time"
        quality_config["lookback_seconds"] = 60
    qualified_table = f"{catalog}.{schema}.{table}"
    live.request(
        "POST",
        f"/workflows/{workflow_id}/publish",
        {
            "definition": {
                "nodes": [
                    {
                        "id": "ctas",
                        "type": "trino_sql",
                        "config": {
                            "sql": f"CREATE TABLE {qualified_table} AS {source_sql}",
                            "output_asset_id": asset_id,
                        },
                        "outputs": [asset_id],
                    },
                    {
                        "id": "quality",
                        "type": "quality_check",
                        "config": quality_config,
                        "inputs": [asset_id],
                    },
                    {
                        "id": "downstream",
                        "type": "trino_sql",
                        "config": {"sql": "SELECT 1 AS must_not_run"},
                    },
                ],
                "edges": [
                    {"source": "ctas", "target": "quality"},
                    {"source": "quality", "target": "downstream"},
                ],
            }
        },
    )
    run = cast(dict[str, object], live.request("POST", f"/workflows/{workflow_id}/runs", {}))
    run_id = int(run["id"])
    for _ in range(90):
        run = cast(dict[str, object], live.request("POST", f"/runs/{run_id}/sync", {}))
        if run["status"] in {"succeeded", "failed", "cancelled"}:
            break
        time.sleep(2)
    if run["status"] != "failed":
        raise RuntimeError(f"{rule} quality violation did not fail the DS run: {run}")
    quality_results = cast(
        list[dict[str, object]], live.request("GET", f"/runs/{run_id}/quality-results")
    )
    result = next(
        (
            item
            for item in quality_results
            if item["node_id"] == "quality" and item["rule"] == rule
        ),
        None,
    )
    if result is None or result["status"] != "failed":
        raise RuntimeError(f"Missing persisted {rule} quality failure: {quality_results}")
    preview = live.request(
        "GET", f"/dataassets/{asset_id}/preview?environment=development&limit=10"
    )
    return {
        "rule": rule,
        "asset_id": asset_id,
        "workflow_id": workflow_id,
        "run_id": run_id,
        "quality_result_id": result["id"],
        "run_status": run["status"],
        "table": qualified_table,
        "preview": preview,
    }


def verify_quality_rules(
    live: LiveVerification, catalog: str, schema: str, table_prefix: str
) -> dict[str, object]:
    workspace = live.get_or_create_workspace()
    workspace_id = int(workspace["id"])
    results = [
        _verify_rule(
            live,
            workspace_id,
            rule,
            catalog,
            schema,
            f"{table_prefix}_{rule}",
        )
        for rule in ("unique", "row_count", "freshness")
    ]
    row_count_run_id = next(item["run_id"] for item in results if item["rule"] == "row_count")
    alerts = cast(
        list[dict[str, object]],
        live.request(
            "POST",
            "/alerts/evaluate",
            {"workspace_id": workspace_id, "environment": "development"},
        ),
    )
    row_count_alerts = [
        alert
        for alert in alerts
        if alert["alert_type"] == "row_count" and alert["run_id"] == row_count_run_id
    ]
    if len(row_count_alerts) != 1 or row_count_alerts[0]["observed_value"] != 1.0:
        raise RuntimeError(f"Missing real row-count alert: {row_count_alerts}")
    return {
        "status": "succeeded",
        "quality_rules": results,
        "row_count_alert": row_count_alerts[0],
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Verify unique, row-count and freshness failures through CTAS and DS"
    )
    parser.add_argument("--base-url", default="http://127.0.0.1:18081")
    parser.add_argument("--token", required=True)
    parser.add_argument("--catalog", default="polaris")
    parser.add_argument("--schema", default="demo")
    parser.add_argument(
        "--table-prefix",
        default=f"t0081_quality_{datetime.now(UTC).strftime('%Y%m%d%H%M%S')}",
    )
    args = parser.parse_args()
    result = verify_quality_rules(
        LiveVerification(args.base_url, args.token), args.catalog, args.schema, args.table_prefix
    )
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
