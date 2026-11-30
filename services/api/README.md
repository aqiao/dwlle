# dwlle Control Plane API

FastAPI 控制平面基础工程，默认使用 PostgreSQL 持久化。当前提供 OIDC/JWT 认证、Workspace 级 RBAC、关键写操作审计，以及 Workspace、Scenario、Workflow、不可变 WorkflowVersion 和 Run API。发布版本可单向编译到 DolphinScheduler 3.4.3，手动运行可同步状态，Viewer 可读取受控脱敏日志、失败诊断并提交自己的反馈。诊断默认使用确定性规则，也可通过环境配置启用 Amazon Bedrock；MCP 尚未接入。

## 启动

```bash
cd services/api
uv sync --extra dev
uv run uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

默认地址：

- 健康检查：`http://127.0.0.1:8000/health`
- OpenAPI：`http://127.0.0.1:8000/docs`
- 当前用户：`http://127.0.0.1:8000/api/v1/auth/me`
- Workspace API：`http://127.0.0.1:8000/api/v1/workspaces`

## Keycloak 与 OIDC 配置

运行前提是按 ADR-0016 部署 Keycloak `26.8.1`，并准备 Realm、上游 OIDC Provider 和 `dwlle-web` Public Client。Web Client 必须启用 Authorization Code + PKCE，禁止 implicit flow；Redirect URI 和 Web Origin 只填写实际 dwlle-web 地址。

API 通过以下环境变量配置：

| 变量 | 默认值 | 说明 |
|---|---|---|
| `DWLLE_OIDC_ISSUER` | `http://127.0.0.1:8080/realms/dwlle` | 必须与 Token 的 `iss` 完全一致 |
| `DWLLE_OIDC_AUDIENCE` | `dwlle-api` | 必须与 Token 的 `aud` 匹配 |
| `DWLLE_OIDC_JWKS_URL` | 空 | 可选；默认使用 Keycloak issuer 下的 `protocol/openid-connect/certs` |
| `DWLLE_OIDC_ALGORITHMS` | `RS256` | 允许的签名算法，多个值用逗号分隔 |

在 Keycloak 中为 Web Client 配置 Audience Mapper，使 Access Token 包含 `dwlle-api` audience。API 使用 JWKS 验证签名、issuer、audience、`iat` 和 `exp`；OIDC Token 中的角色不会转化为 dwlle 权限。

## DolphinScheduler 配置

发布和手动运行需要可用的 DolphinScheduler 3.4.3 项目、API Token 和 Trino 数据源。所有 DS 请求集中在 `app/clients/dolphinscheduler.py`，Token 只从服务端配置读取：

| 变量 | 默认值 | 说明 |
|---|---|---|
| `DWLLE_DS_BASE_URL` | 空 | DS 上下文根，例如 `http://dolphinscheduler:12345/dolphinscheduler` |
| `DWLLE_DS_PROJECT_CODE` | `0` | DS 项目 code，必须为正整数 |
| `DWLLE_DS_TOKEN` | 空 | DS 服务账号 API Token，通过密钥管理注入 |
| `DWLLE_DS_TIMEOUT_SECONDS` | `10.0` | 每次 DS HTTP 请求的超时时间 |
| `DWLLE_DS_TENANT_CODE` | `default` | 执行任务的 DS 租户 code |
| `DWLLE_DS_TRINO_DATASOURCE_ID` | `0` | DS 中 Trino 数据源 ID，必须为正整数 |

未配置、连接失败、超时、认证失败或 DS 业务错误都会返回明确错误，不会生成本地伪造的成功运行。`quality_check` 目前仅支持 `not_null`，编译时必须能从当前 Workflow Environment 的 DataAssetBinding 得到经过校验的物理表名。

`GET /api/v1/runs/{id}/logs?limit=100` 由服务端 DS client 获取任务日志，返回最多 100 条、每条最多 4000 字符的脱敏内容。浏览器不会收到 DS 地址或 Token，也不直接访问 DS。

## AI 诊断配置

诊断默认使用规则摘要，不调用模型。启用 Bedrock 时通过工作负载身份授权目标模型，不配置长期访问密钥：

| 变量 | 默认值 | 说明 |
|---|---|---|
| `DWLLE_MODEL_PROVIDER` | `rule` | `rule` 表示仅用规则；`bedrock` 启用 Amazon Bedrock |
| `DWLLE_BEDROCK_REGION` | 空 | Bedrock Runtime 所在 Global Region，启用时必须配置 |
| `DWLLE_BEDROCK_MODEL_ID` | `anthropic.claude-sonnet-5-5` | 固定模型 ID，不使用浮动别名 |
| `DWLLE_BEDROCK_TIMEOUT_SECONDS` | `15` | 模型连接和读取超时，允许 1～60 秒 |

发送模型前会收集并脱敏失败日志、最近运行、执行的 WorkflowVersion 和最近版本变更。模型没有工具或写权限，只返回摘要、最多三个带证据引用的根因候选和人工建议。模型不可用、响应无效或引用未知证据时自动保留规则摘要，不自动修改 Workflow、重启、扩容或执行 SQL 修复。中国区可用性不在当前实现声明范围内。

## Trino 查询配置

交互查询通过 `POST /api/v1/queries` 执行，仅允许单条 SELECT/WITH；写操作、多语句和 CTAS 会被拒绝。服务端限制执行超时和实际返回行数，查询历史保存在当前应用进程内。

| 变量 | 默认值 | 说明 |
|---|---|---|
| `DWLLE_TRINO_BASE_URL` | 空 | Trino 协调员地址，未配置时查询明确失败 |
| `DWLLE_TRINO_USER` | `dwlle` | Trino 受限服务身份 |
| `DWLLE_TRINO_CATALOG` | 空 | 可选默认 Catalog，SQL 也可使用完全限定表名 |
| `DWLLE_TRINO_SCHEMA` | 空 | 可选默认 Schema |
| `DWLLE_TRINO_TIMEOUT_SECONDS` | `30` | 查询总超时，允许 1～300 秒 |

## 用户与角色引导

首次持有效 Token 访问时，API 按 `issuer + subject` 创建或更新用户身份。新用户默认没有任何 Tenant 或 Workspace 权限，不开放自助注册。

首个 Tenant Admin 通过控制平面命令引导，不需要在浏览器或数据库中写入明文密钥：

```bash
uv run python scripts/provision_admin.py \
  --issuer 'http://127.0.0.1:8080/realms/dwlle' \
  --subject '<keycloak-user-sub>' \
  --tenant-id 'tenant-a' \
  --email 'admin@example.com' \
  --name 'Tenant Admin'
```

Admin 可通过 `/api/v1/workspaces/{id}/members` 为已经至少认证一次的用户授予 `Admin`、`Developer` 或 `Viewer`。角色语义：

- `Viewer`：读取 Workspace、Scenario、Workflow、Run、脱敏日志和诊断，并可提交或修改自己的诊断反馈。
- `Developer`：包含 Viewer 权限，并可创建 Scenario/Workflow、发布版本和手动运行。
- `Admin`：包含 Developer 权限，并可管理 Workspace 成员；Tenant Admin 还可创建 Workspace。

`X-Tenant-Id` 不再是身份或租户上下文来源。Tenant 和 Workspace 均由本地 `RoleBinding` 决定。

## 示例

```bash
curl -H "Authorization: Bearer $ACCESS_TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{"tenant_id":"tenant-a","workspace_key":"retail","name":"零售经营分析","environment":"production"}' \
  http://127.0.0.1:8000/api/v1/workspaces

curl -H "Authorization: Bearer $ACCESS_TOKEN" \
  http://127.0.0.1:8000/api/v1/workspaces
```

## 检查

```bash
uv run ruff check .
uv run mypy app
uv run pytest
```

测试使用本地 RSA 密钥签发真实 JWT，并模拟 JWKS 公钥返回，不需要启动 Keycloak。默认连接是 `postgresql+psycopg://aqiao@127.0.0.1:5432/dwlle`。可用 `DWLLE_DATABASE_URL` 修改连接；生产环境通过 Secrets Manager 注入。

## API 资源

- `GET /api/v1/auth/me`
- `POST/GET /api/v1/workspaces`
- `GET /api/v1/workspaces/{id}`
- `GET/PUT /api/v1/workspaces/{id}/members`
- `DELETE /api/v1/workspaces/{id}/members/{user_id}`
- `GET/POST /api/v1/dataassets?workspace_id=1`
- `GET /api/v1/dataassets/{asset_id}`
- `GET/PUT /api/v1/dataassets/{asset_id}/bindings/{environment}`
- `GET /api/v1/dataassets/{asset_id}/bindings`
- `GET/POST /api/v1/queries?workspace_id=1`
- `POST/GET /api/v1/scenarios?workspace_id=1`
- `GET /api/v1/scenarios/{id}`
- `POST/GET /api/v1/workflows?workspace_id=1`
- `GET /api/v1/workflows/{id}`
- `POST /api/v1/workflows/{id}/publish`
- `GET /api/v1/workflows/{id}/versions`
- `POST /api/v1/workflows/{id}/runs`
- `GET /api/v1/runs?workspace_id=1&workflow_id=1`
- `GET /api/v1/runs/{id}`
- `POST /api/v1/runs/{id}/sync`
- `GET /api/v1/runs/{id}/logs?limit=100`
- `GET /api/v1/runs/{id}/diagnosis`
- `PUT /api/v1/runs/{id}/diagnosis/feedback`
