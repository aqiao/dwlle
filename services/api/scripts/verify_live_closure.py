import argparse
import json
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen


class LiveVerification:
    def __init__(self, base_url: str, token: str) -> None:
        self.base_url = base_url.rstrip("/")
        self.token = token

    def request(
        self, method: str, path: str, payload: dict[str, object] | None = None
    ) -> object:
        body = json.dumps(payload).encode() if payload is not None else None
        request = Request(
            f"{self.base_url}/api/v1{path}",
            data=body,
            method=method,
            headers={
                "Authorization": f"Bearer {self.token}",
                "Accept": "application/json",
                "Content-Type": "application/json",
            },
        )
        try:
            with urlopen(request, timeout=60) as response:
                return json.loads(response.read())
        except HTTPError as error:
            detail = error.read().decode(errors="replace")[:1000]
            raise RuntimeError(f"{method} {path} returned HTTP {error.code}: {detail}") from error

    def get_or_create_workspace(self) -> dict[str, object]:
        workspaces = self.request("GET", "/workspaces")
        existing = next(
            (item for item in workspaces if item["workspace_key"] == "alpha-live"), None
        )
        if existing is not None:
            return existing
        return self.request(
            "POST",
            "/workspaces",
            {
                "tenant_id": "tenant-a",
                "workspace_key": "alpha-live",
                "name": "Alpha Live Verification",
                "environment": "development",
            },
        )

    def get_or_create_dataset(self, workspace_id: int) -> dict[str, object]:
        assets = self.request("GET", f"/dataassets?workspace_id={workspace_id}")
        existing = next((item for item in assets if item["asset_key"] == "events"), None)
        if existing is not None:
            return existing
        return self.request(
            "POST",
            "/dataassets",
            {
                "workspace_id": workspace_id,
                "asset_key": "events",
                "name": "Demo Events",
                "asset_type": "dataset",
                "description": "Existing dev-global Iceberg demo table",
                "owner": "alpha-admin",
                "tags": ["alpha", "verification"],
                "config": {"format": "iceberg"},
            },
        )

    def get_or_create_workflow(self, workspace_id: int, failing: bool = False) -> dict[str, object]:
        workflow_key = "events-quality-failure" if failing else "events-quality"
        workflows = self.request("GET", f"/workflows?workspace_id={workspace_id}")
        existing = next(
            (item for item in workflows if item["workflow_key"] == workflow_key), None
        )
        if existing is not None:
            return existing
        return self.request(
            "POST",
            "/workflows",
            {
                "workspace_id": workspace_id,
                "workflow_key": workflow_key,
                "name": "Events Failure Verification" if failing else "Events Quality Verification",
                "description": "Minimum Alpha live closure",
                "environment": "development",
            },
        )

    def ensure_published(
        self, workflow_id: int, asset_id: int, republish: bool, failing: bool = False
    ) -> dict[str, object]:
        versions = self.request("GET", f"/workflows/{workflow_id}/versions")
        if versions and not republish:
            return versions[0]
        sql = (
            "SELECT * FROM polaris.demo.table_that_does_not_exist"
            if failing
            else "SELECT id, event_type, user_id FROM polaris.demo.events"
        )
        return self.request(
            "POST",
            f"/workflows/{workflow_id}/publish",
            {
                "definition": {
                    "nodes": [
                        {
                            "id": "sql-1",
                            "type": "trino_sql",
                            "name": "Trigger failure" if failing else "Read demo events",
                            "config": {
                                "sql": sql,
                                "output_asset_id": asset_id,
                            },
                            "inputs": [],
                            "outputs": [asset_id],
                        },
                        {
                            "id": "quality-1",
                            "type": "quality_check",
                            "name": "Event ID not null",
                            "config": {
                                "rule": "not_null",
                                "dataset_asset_id": asset_id,
                                "column": "id",
                            },
                            "inputs": [asset_id],
                            "outputs": [],
                        },
                    ],
                    "edges": [{"source": "sql-1", "target": "quality-1"}],
                }
            },
        )

    def verify_run(
        self, workspace_id: int, workflow_id: int, expected_status: str = "succeeded"
    ) -> dict[str, object]:
        runs = self.request(
            "GET", f"/runs?workspace_id={workspace_id}&workflow_id={workflow_id}"
        )
        run = runs[0] if runs else self.request("POST", f"/workflows/{workflow_id}/runs", {})
        for _ in range(90):
            run = self.request("POST", f"/runs/{run['id']}/sync", {})
            if run["status"] in {"succeeded", "failed", "cancelled"}:
                break
            time.sleep(2)
        if run["status"] != expected_status:
            diagnosis = self.request("GET", f"/runs/{run['id']}/diagnosis")
            raise RuntimeError(f"Live DS run failed: {run}; diagnosis: {diagnosis}")
        return run

    def verify_failed_run(self, workspace_id: int, workflow_id: int) -> dict[str, object]:
        run = self.verify_run(workspace_id, workflow_id, expected_status="failed")
        diagnosis = self.request("GET", f"/runs/{run['id']}/diagnosis")
        if diagnosis["source"] != "rule" or not diagnosis["evidence"]:
            raise RuntimeError(f"Rule diagnosis is missing evidence: {diagnosis}")
        return diagnosis

    def verify_queries(self, workspace_id: int) -> dict[str, object]:
        result = self.request(
            "POST",
            "/queries",
            {
                "workspace_id": workspace_id,
                "environment": "development",
                "sql": "SELECT id, event_type, user_id FROM polaris.demo.events",
                "max_rows": 100,
            },
        )
        if result["status"] != "succeeded" or result["rows"] != [[1, "page_view", 101]]:
            raise RuntimeError(f"Unexpected live Trino result: {result}")
        limited = self.request(
            "POST",
            "/queries",
            {
                "workspace_id": workspace_id,
                "environment": "development",
                "sql": "SELECT 1 AS id FROM polaris.demo.events",
                "max_rows": 1,
            },
        )
        if limited["status"] != "succeeded" or limited["row_count"] > 1:
            raise RuntimeError(f"Trino row limit was not enforced: {limited}")
        return result

    def run(self, republish: bool) -> dict[str, object]:
        workspace = self.get_or_create_workspace()
        dataset = self.get_or_create_dataset(workspace["id"])
        self.request(
            "PUT",
            f"/dataassets/{dataset['id']}/bindings/development",
            {
                "secret_ref": "dwlle/development/demo-events",
                "catalog": "polaris",
                "database_name": "demo",
                "table_name": "events",
                "connection_config": {},
            },
        )
        workflow = self.get_or_create_workflow(workspace["id"])
        version = self.ensure_published(workflow["id"], dataset["id"], republish)
        run = self.verify_run(workspace["id"], workflow["id"])
        failure_workflow = self.get_or_create_workflow(workspace["id"], failing=True)
        self.ensure_published(
            failure_workflow["id"], dataset["id"], republish, failing=True
        )
        diagnosis = self.verify_failed_run(workspace["id"], failure_workflow["id"])
        query = self.verify_queries(workspace["id"])
        return {
            "workspace_id": workspace["id"],
            "asset_id": dataset["id"],
            "workflow_id": workflow["id"],
            "workflow_version": version["version"],
            "external_workflow_code": version["external_workflow_code"],
            "run_id": run["id"],
            "run_status": run["status"],
            "failure_workflow_id": failure_workflow["id"],
            "diagnosis_summary": diagnosis["summary"],
            "diagnosis_source": diagnosis["source"],
            "query_id": query["query_id"],
            "query_rows": query["rows"],
        }


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Verify the minimum Alpha closure against a live API"
    )
    parser.add_argument("--base-url", default="http://127.0.0.1:18081")
    parser.add_argument("--token", required=True)
    parser.add_argument("--republish", action="store_true")
    args = parser.parse_args()
    result = LiveVerification(args.base_url, args.token).run(args.republish)
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
