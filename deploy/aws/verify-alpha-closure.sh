#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
ENV_NAME="${1:-dev-global}"
REPUBLISH="${2:-}"
: "${AWS_PROFILE:?Set AWS_PROFILE before verifying}"
AWS_REGION="${AWS_REGION:-$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["region"])' "$ROOT_DIR/infra/config/$ENV_NAME.json")}"
export AWS_REGION
LOCAL_OIDC_PORT="${LOCAL_OIDC_PORT:-18080}"
LOCAL_API_PORT="${LOCAL_API_PORT:-18081}"
LOCAL_TRINO_PORT="${LOCAL_TRINO_PORT:-18082}"
LOCAL_DS_PORT="${LOCAL_DS_PORT:-12345}"
ISSUER="http://127.0.0.1:$LOCAL_OIDC_PORT/realms/dwlle"
DS_BASE_URL="http://127.0.0.1:$LOCAL_DS_PORT/dolphinscheduler"
WORK_DIR="$ROOT_DIR/artifacts/keycloak-verify"
DATABASE_PATH="$WORK_DIR/alpha-live.db"
DATABASE_URL="sqlite:///$DATABASE_PATH"
DS_PROJECT_NAME="${DS_PROJECT_NAME:-dwlle}"
if [[ "${USE_RDS:-0}" == "1" ]]; then
  DS_PROJECT_NAME="${DS_PROJECT_NAME:-dwlle-rds}"
  RDS_SCHEMA="${RDS_SCHEMA:-dwlle}"
fi
REMOTE_FORWARD_COMMAND_IDS=()
LOCAL_FORWARD_PIDS=()
API_PID=""
WEB_PID=""
mkdir -p "$WORK_DIR"

cleanup() {
  if [[ -n "$WEB_PID" ]]; then
    kill "$WEB_PID" >/dev/null 2>&1 || true
  fi
  if [[ -n "$API_PID" ]]; then
    kill "$API_PID" >/dev/null 2>&1 || true
    wait "$API_PID" >/dev/null 2>&1 || true
  fi
  for pid in "${LOCAL_FORWARD_PIDS[@]:-}"; do
    kill "$pid" >/dev/null 2>&1 || true
  done
  for command_id in "${REMOTE_FORWARD_COMMAND_IDS[@]:-}"; do
    aws ssm cancel-command --command-id "$command_id" >/dev/null 2>&1 || true
  done
  rm -f "$WORK_DIR"/alpha-live-*.json \
    "$WORK_DIR"/alpha-live-*.html "$WORK_DIR"/alpha-live-*.txt \
    "$WORK_DIR"/alpha-live-cookies.txt
}
trap cleanup EXIT

outputs="$(aws cloudformation describe-stacks \
  --stack-name "Dwlle-$ENV_NAME-DataPlane" \
  --query 'Stacks[0].Outputs' --output json)"
while IFS='|' read -r key value; do
  case "$key" in
    ClusterName) CLUSTER_NAME="$value" ;;
    BastionInstanceId) BASTION_INSTANCE_ID="$value" ;;
    KeycloakAlphaUserSecretArn) KEYCLOAK_ALPHA_USER_SECRET_ARN="$value" ;;
    DatabaseSecretArn) DATABASE_SECRET_ARN="$value" ;;
  esac
done < <(OUTPUTS="$outputs" python3 -c 'import json,os; [print("|".join([x["OutputKey"],x["OutputValue"]])) for x in json.loads(os.environ["OUTPUTS"])]')
: "${CLUSTER_NAME:?}" "${BASTION_INSTANCE_ID:?}" "${KEYCLOAK_ALPHA_USER_SECRET_ARN:?}"

remote_base="aws eks update-kubeconfig --name $CLUSTER_NAME --region $AWS_REGION && export KUBECONFIG=/root/.kube/config && cluster_arn=\$(aws eks describe-cluster --name $CLUSTER_NAME --region $AWS_REGION --query cluster.arn --output text) && kubectl config use-context \$cluster_arn"
start_forward() {
  local service="$1" target_port="$2" remote_port="$3" local_port="$4"
  local remote_command parameters command_id
  remote_command="$remote_base && kubectl port-forward service/$service -n dwlle $remote_port:$target_port --address 127.0.0.1"
  parameters="$(COMMAND="$remote_command" python3 -c 'import json,os; print(json.dumps({"commands":[os.environ["COMMAND"]],"executionTimeout":["1800"]}))')"
  command_id="$(aws ssm send-command \
    --instance-ids "$BASTION_INSTANCE_ID" \
    --document-name AWS-RunShellScript \
    --comment "Forward $service for Alpha closure verification" \
    --parameters "$parameters" --query 'Command.CommandId' --output text)"
  REMOTE_FORWARD_COMMAND_IDS+=("$command_id")
  (
    exec aws ssm start-session \
      --target "$BASTION_INSTANCE_ID" \
      --document-name AWS-StartPortForwardingSession \
      --parameters "{\"portNumber\":[\"$remote_port\"],\"localPortNumber\":[\"$local_port\"]}"
  ) >"$WORK_DIR/alpha-live-$service-forward.log" 2>&1 &
  LOCAL_FORWARD_PIDS+=("$!")
}

echo "[dwlle] Starting private Keycloak, DolphinScheduler, and Trino forwarding"
start_forward keycloak 8080 "$LOCAL_OIDC_PORT" "$LOCAL_OIDC_PORT"
start_forward dolphinscheduler 12345 "$LOCAL_DS_PORT" "$LOCAL_DS_PORT"
start_forward trino 8080 "$LOCAL_TRINO_PORT" "$LOCAL_TRINO_PORT"

for _ in {1..45}; do
  if curl --silent --fail "$ISSUER/.well-known/openid-configuration" >"$WORK_DIR/alpha-live-discovery.json" \
    && curl --silent --fail "http://127.0.0.1:$LOCAL_TRINO_PORT/v1/info" >"$WORK_DIR/alpha-live-trino-info.json" \
    && curl --silent --fail "$DS_BASE_URL/ui/" >/dev/null; then
    break
  fi
  sleep 2
done
python3 -c 'import json,sys; data=json.load(open(sys.argv[1])); assert data["issuer"] == sys.argv[2]' \
  "$WORK_DIR/alpha-live-discovery.json" "$ISSUER"
echo "[dwlle] Verified private engine connectivity"

if [[ -z "${DS_API_TOKEN:-}" ]]; then
  : "${DS_ADMIN_PASSWORD:?Set DS_ADMIN_PASSWORD for first-time DS bootstrap, or provide DS_API_TOKEN}"
  login_response="$(curl --silent --show-error --fail-with-body \
    -d userName=admin -d "userPassword=$DS_ADMIN_PASSWORD" "$DS_BASE_URL/login")"
  ds_session="$(RESPONSE="$login_response" python3 -c 'import json,os; print(json.loads(os.environ["RESPONSE"])["data"]["sessionId"])')"
  unset login_response DS_ADMIN_PASSWORD
  projects_response="$(curl --silent --show-error --fail-with-body \
    -H "sessionId: $ds_session" "$DS_BASE_URL/projects?pageNo=1&pageSize=20&searchVal=")"
  DS_PROJECT_CODE="$(RESPONSE="$projects_response" PROJECT_NAME="$DS_PROJECT_NAME" python3 -c 'import json,os; d=json.loads(os.environ["RESPONSE"]); items=(d.get("data") or {}).get("totalList",[]); print(next((str(x["code"]) for x in items if x.get("name")==os.environ["PROJECT_NAME"]),""))')"
  if [[ -z "$DS_PROJECT_CODE" ]]; then
    project_response="$(curl --silent --show-error --fail-with-body \
      -X POST -H "sessionId: $ds_session" \
      --data-urlencode "projectName=$DS_PROJECT_NAME" \
      --data-urlencode description='dwlle Alpha control plane' "$DS_BASE_URL/projects")"
    DS_PROJECT_CODE="$(RESPONSE="$project_response" python3 -c 'import json,os; d=json.loads(os.environ["RESPONSE"]); assert d.get("code")==0,d; print(d["data"]["code"])')"
  fi
  datasources_response="$(curl --silent --show-error --fail-with-body \
    -H "sessionId: $ds_session" "$DS_BASE_URL/datasources?pageNo=1&pageSize=20&searchVal=")"
  DS_TRINO_DATASOURCE_ID="$(RESPONSE="$datasources_response" python3 -c 'import json,os; d=json.loads(os.environ["RESPONSE"]); items=(d.get("data") or {}).get("totalList",[]); print(next((str(x["id"]) for x in items if x.get("name")=="dwlle-trino"),""))')"
  if [[ -z "$DS_TRINO_DATASOURCE_ID" ]]; then
    datasource_json="$(python3 -c 'import json; print(json.dumps({"type":"TRINO","label":"TRINO","name":"dwlle-trino","note":"dwlle Alpha Trino","host":"trino","port":8080,"principal":"","javaSecurityKrb5Conf":"","loginUserKeytabUsername":"","loginUserKeytabPath":"","mode":"","userName":"dwlle","password":"","database":"polaris","connectType":"","other":{},"endpoint":"","MSIClientId":"","dbUser":"","datawarehouse":""}))')"
    datasource_response="$(curl --silent --show-error --fail-with-body \
      -X POST -H "sessionId: $ds_session" -H 'Content-Type: application/json' \
      --data-binary "$datasource_json" "$DS_BASE_URL/datasources")"
    DS_TRINO_DATASOURCE_ID="$(RESPONSE="$datasource_response" python3 -c 'import json,os; d=json.loads(os.environ["RESPONSE"]); assert d.get("code")==0,d; print(d["data"]["id"])')"
  fi
  tokens_response="$(curl --silent --show-error --fail-with-body \
    -H "sessionId: $ds_session" "$DS_BASE_URL/access-tokens")"
  DS_API_TOKEN="$(RESPONSE="$tokens_response" python3 -c 'import json,os; d=json.loads(os.environ["RESPONSE"]); data=d.get("data") or {}; items=data.get("totalList",[]); print(next((x["token"] for x in items if x.get("userId")==1 and x.get("token")),""))')"
  if [[ -z "$DS_API_TOKEN" ]]; then
    DS_API_TOKEN="$(python3 -c 'import secrets; print(secrets.token_urlsafe(36))')"
    token_response="$(curl --silent --show-error --fail-with-body \
      -X POST -H "sessionId: $ds_session" \
      --data-urlencode userId=1 \
      --data-urlencode 'expireTime=2099-12-31 23:59:59' \
      --data-urlencode "token=$DS_API_TOKEN" "$DS_BASE_URL/access-tokens")"
    RESPONSE="$token_response" python3 -c 'import json,os; d=json.loads(os.environ["RESPONSE"]); assert d.get("code")==0,d'
  fi
  unset token_response tokens_response ds_session projects_response project_response
  unset datasources_response datasource_response datasource_json
fi
: "${DS_PROJECT_CODE:?Set DS_PROJECT_CODE or allow bootstrap}" "${DS_TRINO_DATASOURCE_ID:?Set DS_TRINO_DATASOURCE_ID or allow bootstrap}"
echo "[dwlle] DolphinScheduler project and Trino datasource are ready"

alpha_json="$(aws secretsmanager get-secret-value \
  --secret-id "$KEYCLOAK_ALPHA_USER_SECRET_ARN" --query SecretString --output text)"
IFS='|' read -r alpha_user alpha_password <<< "$(SECRET_JSON="$alpha_json" python3 -c 'import json,os; d=json.loads(os.environ["SECRET_JSON"]); print("|".join([d["username"],d["password"]]))')"
code_verifier="$(python3 -c 'import secrets; print(secrets.token_urlsafe(64))')"
code_challenge="$(VERIFIER="$code_verifier" python3 -c 'import base64,hashlib,os; print(base64.urlsafe_b64encode(hashlib.sha256(os.environ["VERIFIER"].encode()).digest()).decode().rstrip("="))')"
oidc_state="$(python3 -c 'import secrets; print(secrets.token_urlsafe(24))')"
oidc_nonce="$(python3 -c 'import secrets; print(secrets.token_urlsafe(24))')"
redirect_uri="http://127.0.0.1:5173"
curl --silent --show-error --fail-with-body --cookie-jar "$WORK_DIR/alpha-live-cookies.txt" \
  --get "$ISSUER/protocol/openid-connect/auth" \
  --data-urlencode client_id=dwlle-web \
  --data-urlencode "redirect_uri=$redirect_uri" \
  --data-urlencode response_type=code \
  --data-urlencode 'scope=openid profile email' \
  --data-urlencode "state=$oidc_state" \
  --data-urlencode "nonce=$oidc_nonce" \
  --data-urlencode "code_challenge=$code_challenge" \
  --data-urlencode code_challenge_method=S256 \
  --output "$WORK_DIR/alpha-live-login.html"
form_action="$(LOGIN_HTML="$WORK_DIR/alpha-live-login.html" python3 -c 'import html,re,os; content=open(os.environ["LOGIN_HTML"]).read(); print(html.unescape(re.search(r"<form[^>]+action=\"([^\"]+)\"", content).group(1)))')"
curl --silent --show-error --cookie "$WORK_DIR/alpha-live-cookies.txt" \
  --data-urlencode "username=$alpha_user" \
  --data-urlencode "password=$alpha_password" \
  --dump-header "$WORK_DIR/alpha-live-login-headers.txt" --output /dev/null "$form_action"
authorization_code="$(HEADERS="$WORK_DIR/alpha-live-login-headers.txt" STATE="$oidc_state" python3 -c 'import os,urllib.parse; lines=open(os.environ["HEADERS"]).read().splitlines(); location=next(line.split(":",1)[1].strip() for line in lines if line.lower().startswith("location:")); parameters=urllib.parse.parse_qs(urllib.parse.urlparse(location).query); assert parameters["state"][0] == os.environ["STATE"]; print(parameters["code"][0])')"
token_response="$(curl --silent --show-error --fail-with-body \
  -d grant_type=authorization_code -d client_id=dwlle-web \
  -d "code=$authorization_code" -d "code_verifier=$code_verifier" \
  -d "redirect_uri=$redirect_uri" "$ISSUER/protocol/openid-connect/token")"
access_token="$(RESPONSE="$token_response" python3 -c 'import json,os; print(json.loads(os.environ["RESPONSE"])["access_token"])')"
subject="$(TOKEN="$access_token" python3 -c 'import base64,json,os; part=os.environ["TOKEN"].split(".")[1]; part += "=" * (-len(part) % 4); print(json.loads(base64.urlsafe_b64decode(part))["sub"])')"
unset alpha_json alpha_password token_response code_verifier authorization_code

if [[ "${USE_RDS:-0}" == "1" ]]; then
  : "${DATABASE_SECRET_ARN:?RDS secret output is required when USE_RDS=1}"
  database_json="$(aws secretsmanager get-secret-value \
    --secret-id "$DATABASE_SECRET_ARN" --query SecretString --output text)"
  IFS='|' read -r db_host db_user db_password <<< "$(SECRET_JSON="$database_json" python3 -c 'import json,os; d=json.loads(os.environ["SECRET_JSON"]); print("|".join([d["host"],d["username"],d["password"]]))')"
  LOCAL_RDS_PORT="${LOCAL_RDS_PORT:-15433}"
  (
    exec aws ssm start-session \
      --target "$BASTION_INSTANCE_ID" \
      --document-name AWS-StartPortForwardingSessionToRemoteHost \
      --parameters "{\"host\":[\"$db_host\"],\"portNumber\":[\"5432\"],\"localPortNumber\":[\"$LOCAL_RDS_PORT\"]}"
  ) >"$WORK_DIR/alpha-live-rds-forward.log" 2>&1 &
  LOCAL_FORWARD_PIDS+=("$!")
  export DB_HOST="$db_host" DB_USER="$db_user" DB_PASSWORD="$db_password" LOCAL_RDS_PORT RDS_SCHEMA
  rds_ready=false
  sleep 5
  for _ in {1..30}; do
    if (
      cd "$ROOT_DIR/services/api"
      uv run python -c 'import os,re,psycopg; schema=os.environ["RDS_SCHEMA"]; assert re.fullmatch(r"[a-z_][a-z0-9_]*",schema),schema; conn=psycopg.connect(host="127.0.0.1",port=int(os.environ["LOCAL_RDS_PORT"]),dbname="dolphinscheduler",user=os.environ["DB_USER"],password=os.environ["DB_PASSWORD"],connect_timeout=3); conn.autocommit=True; conn.execute(f"CREATE SCHEMA IF NOT EXISTS {schema}"); conn.close()'
    ); then
      rds_ready=true
      break
    fi
    sleep 2
  done
  if [[ "$rds_ready" != "true" ]]; then
    echo "[dwlle] RDS forwarding did not become ready" >&2
    exit 1
  fi
  DATABASE_URL="$(DB_USER="$db_user" DB_PASSWORD="$db_password" LOCAL_RDS_PORT="$LOCAL_RDS_PORT" RDS_SCHEMA="$RDS_SCHEMA" python3 -c 'import os,urllib.parse; print("postgresql+psycopg://{}:{}@127.0.0.1:{}/dolphinscheduler?options=-csearch_path%3D{}".format(urllib.parse.quote_plus(os.environ["DB_USER"]),urllib.parse.quote_plus(os.environ["DB_PASSWORD"]),os.environ["LOCAL_RDS_PORT"],os.environ["RDS_SCHEMA"]))')"
  unset database_json db_password DB_PASSWORD
fi

(
  cd "$ROOT_DIR/services/api"
  DWLLE_DATABASE_URL="$DATABASE_URL" uv run python scripts/provision_admin.py \
    --issuer "$ISSUER" --subject "$subject" --tenant-id tenant-a \
    --email alpha-admin@example.com --name 'Alpha Admin'
)
(
  cd "$ROOT_DIR/services/api"
  exec env DWLLE_DATABASE_URL="$DATABASE_URL" \
    DWLLE_OIDC_ISSUER="$ISSUER" DWLLE_OIDC_AUDIENCE=dwlle-api \
    DWLLE_DS_BASE_URL="$DS_BASE_URL" DWLLE_DS_PROJECT_CODE="$DS_PROJECT_CODE" \
    DWLLE_DS_TOKEN="$DS_API_TOKEN" DWLLE_DS_TRINO_DATASOURCE_ID="$DS_TRINO_DATASOURCE_ID" \
    DWLLE_TRINO_BASE_URL="http://127.0.0.1:$LOCAL_TRINO_PORT" \
    .venv/bin/uvicorn app.main:app --host 127.0.0.1 --port "$LOCAL_API_PORT"
) >"$WORK_DIR/alpha-live-api.log" 2>&1 &
API_PID=$!
for _ in {1..45}; do
  if curl --silent --fail "http://127.0.0.1:$LOCAL_API_PORT/health" >/dev/null; then
    break
  fi
  sleep 1
done

if [[ "${KEEP_ALIVE:-0}" == "1" ]]; then
  (
    cd "$ROOT_DIR/web"
    exec env VITE_OIDC_ISSUER="$ISSUER" \
      VITE_API_PROXY_TARGET="http://127.0.0.1:$LOCAL_API_PORT" \
      npm run dev -- --host 127.0.0.1 --port 5173
  ) >"$WORK_DIR/alpha-live-web.log" 2>&1 &
  WEB_PID=$!
  for _ in {1..45}; do
    if curl --silent --fail "http://127.0.0.1:5173" >/dev/null; then
      break
    fi
    sleep 1
  done
fi

verification_args=(--base-url "http://127.0.0.1:$LOCAL_API_PORT" --token "$access_token")
if [[ "$REPUBLISH" == "--republish" ]]; then
  verification_args+=(--republish)
fi
(
  cd "$ROOT_DIR/services/api"
  uv run python scripts/verify_live_closure.py "${verification_args[@]}"
)
if [[ "${VERIFY_CTAS:-0}" == "1" ]]; then
  (
    cd "$ROOT_DIR/services/api"
    uv run python scripts/verify_ctas_quality.py \
      --base-url "http://127.0.0.1:$LOCAL_API_PORT" --token "$access_token"
  )
  echo "[dwlle] Live CTAS and downstream quality blocking verification passed"
fi
if [[ "${VERIFY_P0:-0}" == "1" ]]; then
  p0_args=(--base-url "http://127.0.0.1:$LOCAL_API_PORT" --token "$access_token")
  if [[ -n "${VIEWER_TOKEN:-}" ]]; then
    p0_args+=(--viewer-token "$VIEWER_TOKEN")
  fi
  (
    cd "$ROOT_DIR/services/api"
    uv run python scripts/verify_alpha_p0.py "${p0_args[@]}"
  )
  echo "[dwlle] Alpha P0 API verification passed"
fi
echo "[dwlle] Minimum Alpha live closure verification passed"
if [[ "${KEEP_ALIVE:-0}" == "1" ]]; then
  echo "[dwlle] Demo is available at http://127.0.0.1:5173 until this process is stopped"
  wait "$WEB_PID"
fi
