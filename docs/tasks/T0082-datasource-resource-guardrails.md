# T0082：DataSource 连接测试与 Workspace 资源护栏

状态：已实现待验收
日期：2026-11-30
基线：`4643ac1`
关联任务：[T0079 Alpha 原 P0 剩余能力集成](T0079-alpha-p0-completion.md)

## 完成内容

### SecretProvider 与 DataSource 连接测试

- 新增窄接口 `SecretProvider.get_secret(secret_ref) -> str`；`AwsSecretsManagerProvider` 只调用 AWS Secrets Manager 的 `GetSecretValue`，不保存密钥到领域模型，不记录密钥日志。
- AWS 适配使用 `boto3`。现有标准库 Trino 适配器可以继续执行查询，但不能替代 AWS SigV4、凭证链和 Secrets Manager SDK 能力，因此新增 `boto3>=1.35,<2`，并同步更新 `pyproject.toml` 与 `uv.lock`。测试通过注入 fake Secrets Manager client 完成，不访问 AWS。
- 新增 `POST /api/v1/dataassets/{asset_id}/connection-test?environment=development`，要求 Workspace Developer 及以上角色，返回 `{ "status": "succeeded|failed", "summary": "..." }`。
- 仅支持 Trino；`DataAsset.config.engine` 缺省时按现有 dev-global Trino 路径处理，其他引擎明确返回 `Unsupported DataSource engine; only trino is supported`。不增加多引擎实现。
- 连接配置使用 Environment 对应 DataAssetBinding 的 `base_url`，或 `host`/`port`/`scheme`；未提供主机时回退到现有 `DWLLE_TRINO_BASE_URL`。连接探针执行真实 Trino `SELECT 1`，未配置或失败时不伪造成功。
- 非空 `secret_ref` 通过 SecretProvider 解析 JSON `{"username":"...","password":"..."}`，仅用于本次 Trino Basic Authentication。响应、审计和公开错误不包含密码、Token、SecretString 或底层连接错误。

### WorkspaceQuota 与管理 API

新增 `workspace_quotas` 表，以 `workspace_id` 为主键。新 Workspace 同事务创建默认配额；已有 Workspace 首次读取或执行限制时补建默认值，既有 API 响应不变。

| 字段 | 默认值 | 限制 |
|---|---:|---|
| `max_concurrent_runs` | 5 | 创建 Run 前统计同 Workspace 的 `queued`/`running` Run；达到上限返回 HTTP 429 |
| `query_timeout_seconds` | 30 | 与全局 Trino 超时取较小值，允许配置 1～300 秒 |
| `max_result_rows` | 1000 | 与用户请求的 `max_rows` 取较小值，并继续由 Trino client 截断和取消分页 |
| `max_scan_bytes` | 10 GiB | 查询结束后依据 Trino 统计检查，超限将查询记录标记为失败 |

- `GET /api/v1/workspaces/{workspace_id}/quota`：Viewer 及以上可读。
- `PUT /api/v1/workspaces/{workspace_id}/quota`：仅 Admin 可全量更新，成功更新写审计；Developer 和其他 Tenant 的 Admin 均不能修改。
- Run 并发检查在调用 DolphinScheduler 前完成；完成或失败的 Run 不再占用并发额度，其他 Workspace/Tenant 的 Run 不计入。

## 扫描量限制的真实边界

本实现**不是硬性的执行前扫描预防**，不得据此宣称超额扫描不会发生。

Trino client 从 statement 响应的 `stats.physicalInputBytes` 读取实际物理输入字节；该字段不可用时回退到 `processedInputBytes`。查询执行结束后，如果报告值大于 Workspace `max_scan_bytes`，API 返回既有 Query 结构中的 `status=failed`、`error_summary=Workspace scan byte quota exceeded after query execution`，且不返回结果行。

- 查询已经执行，扫描和相关成本可能已经产生；当前实现是在执行后诚实判定失败。
- Trino 未提供上述统计时无法判定是否超限，查询不会伪造成已实施扫描限制。
- 达到结果行数上限时 client 会取消后续分页，此时可获得的扫描统计可能只是已执行部分的统计。
- 真正的执行前扫描预防需要后续在 dev-global Trino 资源组、会话/策略能力上单独设计和实测。

## 验证

在 `services/api` 执行：

```bash
uv sync --extra dev
uv run ruff check .
uv run mypy app
uv run pytest
```

自动化覆盖：fake AWS Secrets Manager 成功/错误脱敏、Trino 成功/失败/不支持引擎、密钥不进入响应和审计、跨 Tenant 连接测试拒绝、配额默认值与旧 Workspace 补建、Developer/跨 Tenant 修改拒绝、两 Tenant 配额和并发隔离、完成 Run 释放额度、查询超时/结果行数、执行后扫描超限，以及统计缺失时不伪造限制。

### 验收标准核对

- [x] SecretProvider、AWS 适配和 fake 测试 —— `uv run pytest`，103 passed；未访问 AWS。
- [x] Trino 连接测试、明确不支持错误及密钥脱敏 —— `tests/test_connection_tests.py`、`tests/test_secrets.py` 通过。
- [x] 配额默认值、Admin 更新、两 Tenant 隔离及未授权修改拒绝 —— `tests/test_workspace_quotas.py` 通过。
- [x] Run 并发、查询超时和结果行数限制 —— 全量 pytest 通过。
- [x] 扫描量执行后失败及限制说明 —— Trino stats 单测、扫描超限/统计缺失测试通过；未宣称执行前硬预防。
- [x] Python 质量门禁 —— `uv run ruff check .` 通过；`uv run mypy app` 严格模式无问题；`uv run pytest` 为 103 passed、总覆盖率 91%。仅有上游 Starlette TestClient 弃用警告。
- [x] 仓库基础设施门禁 —— `npm ci && npm run build && npm run lint && npm test && npx cdk synth -c env=dev-global && npx cdk synth -c env=dev-cn` 成功；Jest 9 passed，两个分区均 synth 成功。仅有既有 CDK AMI 可移植性警告。
- [ ] 真实 dev-global Secrets Manager/Trino 验收 —— 本任务禁止访问 AWS，未执行，需主会话在真实集成环境复验。

## 交付与集成说明

- 未进行 AWS、真实 dev-global Trino 或真实 Secrets Manager 调用；fake 结果不能作为真实环境验收。
- 未修改 Workflow 生命周期、质量规则、日志/Bedrock 或 Web。
- 应用启动的 `init_db()` 会创建新配额表；集成部署需确保正常执行现有启动流程。
- `boto3` 是唯一新增 Python 依赖，锁文件由 `uv lock` 生成。
