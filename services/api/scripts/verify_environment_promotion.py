import argparse
import copy
import json
import time
from datetime import UTC, datetime
from typing import cast

from verify_live_closure import LiveVerification


def verify_environment_promotion(live: LiveVerification) -> dict[str, object]:
    workspace = live.get_or_create_workspace()
    workspace_id = int(workspace["id"])
    suffix = datetime.now(UTC).strftime("%Y%m%d%H%M%S")
    asset_key = f"alpha-promotion-{suffix}"
    asset = cast(
        dict[str, object],
        live.request(
            "POST",
            "/dataassets",
            {
                "workspace_id": workspace_id,
                "asset_key": asset_key,
                "name": f"Environment promotion {suffix}",
                "asset_type": "dataset",
                "description": "Real development and production binding/publish verification",
                "config": {"format": "iceberg"},
            },
        ),
    )
    asset_id = int(asset["id"])
    binding_ids: dict[str, int] = {}
    for environment in ("development", "production"):
        binding = cast(
            dict[str, object],
            live.request(
                "PUT",
                f"/dataassets/{asset_id}/bindings/{environment}",
                {
                    "secret_ref": f"dwlle/{environment}/trino",
                    "catalog": "polaris",
                    "database_name": "demo",
                    "table_name": "events",
                    "connection_config": {},
                },
            ),
        )
        binding_ids[environment] = int(binding["id"])
    bindings = cast(
        list[dict[str, object]],
        live.request("GET", f"/dataassets/{asset_id}/bindings"),
    )
    secret_refs = {item["environment"]: item["secret_ref"] for item in bindings}
    if secret_refs["development"] == secret_refs["production"]:
        raise RuntimeError("Development and production share a SecretRef")

    definition = {
        "nodes": [
            {
                "id": "sql-1",
                "type": "trino_sql",
                "config": {
                    "sql": "SELECT id, event_type, user_id FROM polaris.demo.events",
                    "output_asset_id": asset_id,
                },
                "outputs": [asset_id],
            },
            {
                "id": "quality-1",
                "type": "quality_check",
                "config": {
                    "rule": "not_null",
                    "dataset_asset_id": asset_id,
                    "column": "id",
                },
                "inputs": [asset_id],
            },
        ],
        "edges": [{"source": "sql-1", "target": "quality-1"}],
    }
    results: dict[str, object] = {}
    published_definitions: list[dict[str, object]] = []
    external_codes: set[int] = set()
    for environment in ("development", "production"):
        workflow = cast(
            dict[str, object],
            live.request(
                "POST",
                "/workflows",
                {
                    "workspace_id": workspace_id,
                    "workflow_key": f"{asset_key}-{environment}"[:50],
                    "name": f"Environment promotion {environment} {suffix}",
                    "environment": environment,
                },
            ),
        )
        workflow_id = int(workflow["id"])
        version = cast(
            dict[str, object],
            live.request(
                "POST",
                f"/workflows/{workflow_id}/publish",
                {"definition": copy.deepcopy(definition)},
            ),
        )
        if version["version"] != 1:
            raise RuntimeError(f"Unexpected {environment} version: {version}")
        external_code = int(version["external_workflow_code"])
        external_codes.add(external_code)
        published_definitions.append(cast(dict[str, object], version["definition"]))
        run = cast(dict[str, object], live.request("POST", f"/workflows/{workflow_id}/runs", {}))
        run_id = int(run["id"])
        for _ in range(90):
            run = cast(dict[str, object], live.request("POST", f"/runs/{run_id}/sync", {}))
            if run["status"] in {"succeeded", "failed", "cancelled"}:
                break
            time.sleep(2)
        if run["status"] != "succeeded":
            raise RuntimeError(f"{environment} run did not succeed: {run}")
        preview = live.request(
            "GET", f"/dataassets/{asset_id}/preview?environment={environment}&limit=1"
        )
        results[environment] = {
            "workflow_id": workflow_id,
            "workflow_version_id": version["id"],
            "external_workflow_code": external_code,
            "run_id": run_id,
            "run_status": run["status"],
            "preview": preview,
        }
    if len(external_codes) != 2 or published_definitions[0] != published_definitions[1]:
        raise RuntimeError(
            "Environment promotion did not preserve one definition with two mappings"
        )
    return {
        "status": "succeeded",
        "scope": "Logical environments in dev-global, not a separate production account",
        "asset_id": asset_id,
        "binding_ids": binding_ids,
        "secret_refs": secret_refs,
        "same_definition": True,
        "distinct_external_mappings": True,
        "environments": results,
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Verify one definition with independent development and production bindings"
    )
    parser.add_argument("--base-url", default="http://127.0.0.1:18081")
    parser.add_argument("--token", required=True)
    args = parser.parse_args()
    result = verify_environment_promotion(LiveVerification(args.base_url, args.token))
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
