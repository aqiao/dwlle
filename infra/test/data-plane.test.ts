import { readFileSync } from "node:fs";
import { join } from "node:path";

const root = join(__dirname, "../../..");

function read(relativePath: string): string {
  return readFileSync(join(root, relativePath), "utf8");
}

describe("data plane deployment inputs", () => {
  test("manifests use immutable ECR images and no sensitive literals", () => {
    for (const name of [
      "dolphinscheduler",
      "polaris",
      "trino",
      "seatunnel",
      "keycloak",
      "metrics-server",
    ]) {
      const manifest = read(`deploy/aws/manifests/${name}.yaml`);
      expect(manifest).toMatch(/__REPOSITORY_URI__@__[A-Z_]+_IMAGE_DIGEST__/);
      expect(manifest).not.toContain(":latest");
      expect(manifest).not.toContain("arn:aws:");
      expect(manifest).not.toContain("amazonaws.com");
    }
  });

  test("deployment entry points require local verified artifacts without public fallbacks", () => {
    const deploy = read("deploy/aws/deploy-data-plane.sh");
    const remote = read("deploy/aws/remote-data-plane.sh");
    for (const script of [deploy, remote]) {
      expect(script).not.toContain("docker pull");
      expect(script).not.toContain("pip install");
      expect(script).not.toContain("wget ");
      expect(script).not.toContain("curl ");
    }
    expect(deploy).toContain('stage-artifacts" --verify-only');
    expect(deploy).toContain('stage-images" --verify-only');
    expect(deploy).toContain("docker load");
    expect(remote).not.toContain("https://");
  });

  test("configuration, secret, and image changes reach running pods", () => {
    const remote = read("deploy/aws/remote-data-plane.sh");
    const expectedAnnotations = new Map([
      ["dolphinscheduler", ["__DS_CONFIG_SHA256__", "__RDS_SECRET_SHA256__"]],
      ["polaris", ["__POLARIS_CONFIG_SHA256__", "__POLARIS_AUTH_SHA256__"]],
      ["trino", ["__TRINO_CONFIG_SHA256__", "__POLARIS_AUTH_SHA256__"]],
      ["keycloak", ["__KEYCLOAK_CONFIG_SHA256__", "__RDS_SECRET_SHA256__"]],
      ["metrics-server", ["__METRICS_SERVER_CONFIG_SHA256__"]],
    ]);
    for (const [name, annotations] of expectedAnnotations) {
      const manifest = read(`deploy/aws/manifests/${name}.yaml`);
      for (const annotation of annotations) {
        expect(manifest).toContain(annotation);
        expect(remote).toContain(annotation);
      }
    }
    expect(remote).toContain("sha256sum");
    expect(remote).not.toContain("manifests/namespace.yaml");
    expect(remote.indexOf("kubectl delete job polaris-setup")).toBeLessThan(
      remote.indexOf("manifests/service-account.yaml"),
    );
  });

  test("Keycloak stays private and configures PKCE and API audience", () => {
    const manifest = read("deploy/aws/manifests/keycloak.yaml");
    const remote = read("deploy/aws/remote-data-plane.sh");
    expect(manifest).toContain("type: ClusterIP");
    expect(manifest).toContain("KC_DB_SCHEMA");
    expect(manifest).toContain('args: ["start"]');
    expect(manifest).toContain("type: Recreate");
    expect(manifest).not.toContain("LoadBalancer");
    expect(remote).toContain("CREATE SCHEMA IF NOT EXISTS keycloak");
    expect(remote).toContain("registrationAllowed=false");
    expect(remote).toContain("--query clientId=dwlle-web");
    expect(remote).not.toContain("--fields id,clientId");
    expect(remote).toContain('attributes."pkce.code.challenge.method"=S256');
    expect(remote).toContain('config."included.custom.audience"=dwlle-api');
    expect(remote).toContain("default-client-scopes");
    expect(remote).toContain("directAccessGrantsEnabled=false");
    expect(remote).toContain("rollout status deployment/keycloak");
    expect(remote).toContain("rollout status deployment/metrics-server");
  });

  test("DolphinScheduler image includes the pinned Trino datasource plugin", () => {
    const dockerfile = read("deploy/local/dolphinscheduler/Dockerfile");
    expect(dockerfile).toContain(
      "artifacts/dolphinscheduler-datasource-trino-3.4.3-shade.jar",
    );
    expect(dockerfile).toContain(
      "artifacts/dolphinscheduler-task-sql-3.4.3-shade.jar",
    );
    expect(dockerfile).toContain("artifacts/postgresql-jdbc-42.7.8.jar");
    for (const server of ["api-server", "worker-server", "standalone-server"]) {
      expect(dockerfile).toContain(server);
    }
    const manifest = read("deploy/aws/manifests/dolphinscheduler.yaml");
    expect(manifest).toContain("type: Recreate");
  });

  test("Alpha live verification uses private forwarding without hardcoded credentials", () => {
    const script = read("deploy/aws/verify-alpha-closure.sh");
    expect(script).toContain("set -euo pipefail");
    expect(script).toContain("AWS-StartPortForwardingSession");
    expect(script).toContain("DS_ADMIN_PASSWORD");
    expect(script).toContain("verify_live_closure.py");
    expect(script).not.toContain("dolphinscheduler123");
    expect(script).not.toContain("docker pull");
    expect(script).not.toContain("pip install");
  });

  test("artifact manifest contains pinned versions and SHA256 values", () => {
    const manifest = JSON.parse(read("versions.json")) as {
      artifacts: { version: string; sha256: string }[];
      images: { version: string; digest: string; sha256: string }[];
    };
    for (const artifact of manifest.artifacts) {
      expect(artifact.version).not.toBe("latest");
      expect(artifact.sha256).toMatch(/^[a-f0-9]{64}$/);
    }
    for (const image of manifest.images) {
      expect(image.version).not.toBe("latest");
      expect(image.digest).toMatch(/^sha256:[a-f0-9]{64}$/);
      expect(image.sha256).toMatch(/^[a-f0-9]{64}$/);
    }
  });
});
