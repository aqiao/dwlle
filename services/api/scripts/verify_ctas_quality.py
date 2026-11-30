import argparse
import json
import re
import time
from datetime import UTC, datetime

from verify_live_closure import LiveVerification

_IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def verify_ctas_quality(
    live: LiveVerification, catalog: str, schema: str, table: str
) -> dict[str, object]:
    if any(not _IDENTIFIER.fullmatch(part) for part in (catalog, schema, table)):
        raise ValueError("CTAS target must use simple SQL identifiers")
    workspace = live.get_or_create_workspace()
    workspace_id = int(workspace["id"])
    asset_key = table.replace("_", "-")[:50]
    asset = live.request(
        "POST",
        "/dataassets",
        {
            "workspace_id": workspace_id,
            "asset_key": asset_key,
            "name": f"CTAS verification {table}",
            "asset_type": "dataset",
            "description": "T0081 live CTAS and downstream quality failure verification",
            "config": {"format": "iceberg"},
        },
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
    workflow = live.request(
        "POST",
        "/workflows",
        {
            "workspace_id": workspace_id,
            "workflow_key": asset_key,
            "name": f"CTAS quality {table}",
            "environment": "development",
        },
    )
    workflow_id = int(workflow["id"])
    qualified_table = f"{catalog}.{schema}.{table}"
    version = live.request(
        "POST",
        f"/workflows/{workflow_id}/publish",
        {
            "definition": {
                "nodes": [
                    {
                        "id": "ctas",
                        "type": "trino_sql",
                        "config": {
                            "sql": (
                                f"CREATE TABLE {qualified_table} AS "
                                "SELECT CAST(NULL AS INTEGER) AS id"
                            ),
                            "output_asset_id": asset_id,
                        },
                        "outputs": [asset_id],
                    },
                    {
                        "id": "quality",
                        "type": "quality_check",
                        "config": {
                            "rule": "not_null",
                            "dataset_asset_id": asset_id,
                            "column": "id",
                        },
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
    run = live.request("POST", f"/workflows/{workflow_id}/runs", {})
    run_id = int(run["id"])
    for _ in range(90):
        run = live.request("POST", f"/runs/{run_id}/sync", {})
        if run["status"] in {"succeeded", "failed", "cancelled"}:
            break
        time.sleep(2)
    if run["status"] != "failed":
        raise RuntimeError(f"Quality violation did not fail the DS run: {run}")
    schema_result = live.request(
        "GET", f"/dataassets/{asset_id}/schema?environment=development"
    )
    preview = live.request(
        "GET", f"/dataassets/{asset_id}/preview?environment=development&limit=10"
    )
    quality_results = live.request("GET", f"/runs/{run_id}/quality-results")
    if not any(
        result["node_id"] == "quality" and result["status"] == "failed"
        for result in quality_results
    ):
        raise RuntimeError(f"Missing persisted quality failure: {quality_results}")
    return {
        "asset_id": asset_id,
        "workflow_version_id": version["id"],
        "run_id": run_id,
        "run_status": run["status"],
        "table": qualified_table,
        "schema": schema_result,
        "preview": preview,
        "quality_results": quality_results,
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Create a new Iceberg table through CTAS and verify downstream quality failure"
    )
    parser.add_argument("--base-url", default="http://127.0.0.1:18081")
    parser.add_argument("--token", required=True)
    parser.add_argument("--catalog", default="polaris")
    parser.add_argument("--schema", default="demo")
    parser.add_argument(
        "--table",
        default=f"t0081_ctas_{datetime.now(UTC).strftime('%Y%m%d%H%M%S')}",
    )
    args = parser.parse_args()
    result = verify_ctas_quality(
        LiveVerification(args.base_url, args.token), args.catalog, args.schema, args.table
    )
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
