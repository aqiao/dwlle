# T0084：Alpha P0 真实 API 验证辅助脚本

状态：待主会话执行真实验收
日期：2026-11-30
关联任务：[T0079 Alpha 原 P0 剩余能力集成](T0079-alpha-p0-completion.md)

## 目标与边界

新增 `services/api/scripts/verify_alpha_p0.py`，复用 `verify_live_closure.py` 的 `LiveVerification`，通过真实 REST API 验证 T0079 的剩余 P0 行为。脚本不导入 AWS SDK、不执行 AWS CLI、不创建 OIDC 用户、不分配角色，也不替换现有 Alpha 管理员的 Authorization Code + PKCE 登录流程。

本任务只交付验证工具和 shell 入口，不把静态检查结果描述为真实 AWS 验收。真实执行、第二用户准备、证据保存及 T0070/T0079 总结论由主会话负责。

## 覆盖检查

1. **Workflow 生命周期**
   - 使用固定 `alpha-p0-lifecycle` Workflow；首次执行发布两个版本，后续执行复用定义。
   - 回滚到最早版本，断言产生新的不可变版本和新的 DolphinScheduler 映射，历史定义及映射不变。
   - PUT 启用 `0 0 6 * * ? *`，随后 PUT `manual`；异常路径也尝试恢复 `manual`。
   - 使用固定失败 Workflow 的真实失败 Run，断言 retry 创建新 Run、`trigger_type=retry`、版本不变且 `attempt` 至少为 2。
2. **DataSourceAsset**
   - 固定 Trino DataSource 使用 API 已有的 Trino 默认连接配置和空 `secret_ref`，真实执行 `SELECT 1` 连接测试。
   - 固定不支持引擎的 DataSource 断言返回标准失败摘要，且不泄露置入的私有连接标记。
3. **Workspace 资源限制**
   - Admin 读取、修改并回读配额；使用 `finally` 恢复执行前捕获的四项配额并校验恢复结果。
   - 三行真实 Trino 结果在 `max_result_rows=1` 时只能返回一行。
   - 10000 × 10000 的受控交叉连接在 1 秒配额下必须真实超时。
   - 默认对 `polaris.demo.events` 执行查询，在 `max_scan_bytes=1` 下必须依据 Trino 实际扫描统计返回执行后超限失败；没有扫描统计或没有触发限制都会使验收失败。
   - 固定慢 Workflow 的第一个 Run 活跃时，第二个创建请求必须返回 429。脚本同步等待本 Workspace 活跃 Run，全部进入终态后才通过；异常路径也会尝试排空运行并恢复配额。
4. **受控日志脱敏**
   - 失败 SQL 包含伪造的 `password=...` 标记，真实任务日志必须包含脱敏占位符且不得包含原标记。没有日志或无法证明发生脱敏都会失败，不会把“未出现标记”误判为脱敏成功。
5. **可选第二 OIDC 用户**
   - 只有提供 `--viewer-token` 时才访问 tenant-b。
   - token 对应用户必须已经是 tenant-b Admin；脚本通过读取 `/auth/me` 校验角色，通过创建或复用 `alpha-live-tenant-b` Workspace 及原值配额 PUT 验证 Admin 能力。
   - 对该用户逐一断言 tenant-a 的 Workspace、DataAsset、Workflow、Run 直接 GET 均返回 403。
   - 未提供 token 时结果明确标记 `skipped`，不能据此宣称第二租户验收完成。

所有成功和失败 stdout 均为 JSON。成功结果只包含资源 ID、状态、计数和布尔结论；不输出 token、SQL、连接串、原始日志或原始查询错误。预期外的 HTTP 错误只返回异常类型，避免转发可能含敏感信息的响应正文。

## 幂等与清理语义

Workspace、DataSource、Workflow 使用固定 key 查找或创建，不重复创建定义。已有失败 Run 会作为下一次 retry 的来源。回滚版本、retry Run 和并发验证 Run 是不可变历史记录，每次执行会有意新增；脚本不删除历史版本或运行记录。

脚本不取消 DS 运行，而是调用现有 sync API 直到终态。若引擎运行超过 `--run-timeout-seconds`，或 schedule/manual、配额恢复失败，脚本会失败，不能声称清理完成。默认单次 Run 等待上限 300 秒、轮询间隔 2 秒，可通过 CLI 调整。

## 主会话执行方式

### 1. 集成分支

将本任务提交合入 T0079 主集成分支。`deploy/aws/verify-alpha-closure.sh` 中保留现有最小闭环及独立 `VERIFY_CTAS=1` 块；新脚本仅由 `VERIFY_P0=1` 触发，顺序在最小闭环和可选 CTAS 之后。

### 2. 基本 P0 实测

先按现有手册准备 `AWS_PROFILE`、DS bootstrap/token 等 shell 既有输入，再由主会话执行：

```bash
VERIFY_P0=1 deploy/aws/verify-alpha-closure.sh dev-global
```

也可在已有 live API 上独立运行：

```bash
cd services/api
uv run python scripts/verify_alpha_p0.py \
  --base-url http://127.0.0.1:18081 \
  --token "$ALPHA_ADMIN_ACCESS_TOKEN"
```

默认扫描查询依赖最小闭环已有的 `polaris.demo.events`。如目标环境使用其他已绑定且确有物理扫描的表，通过 `--scan-sql` 指定只读 SELECT；仍需真实触发执行后扫描限制，不能改用无扫描的常量查询。

### 3. 包含第二用户的完整实测

主会话必须先用既有流程准备第二个真实 OIDC 用户，并在同一个 live API 数据库中预先授予其 tenant-b Admin，再通过现有 Keycloak PKCE 方式取得该用户的 access token。T0084 不自动完成用户或角色准备，也不从 shell 的管理员凭据派生第二用户 token。

将 token 通过环境变量传入可选入口：

```bash
VERIFY_P0=1 VIEWER_TOKEN="$SECOND_OIDC_ACCESS_TOKEN" \
  deploy/aws/verify-alpha-closure.sh dev-global
```

独立运行时改用 `--viewer-token "$SECOND_OIDC_ACCESS_TOKEN"`。主会话应保存安全 JSON 结果和 shell 日志，确认 tenant-b 不是 `skipped` 后，才能把第二租户项记为完成。

## 本任务不覆盖

- 不执行标准部署、AWS 资源检查、备份恢复矩阵或真实云验收；这些仍由 T0079 主会话完成。
- 不创建 Keycloak 用户、不 provision tenant-b Admin、不获取第二用户 token，不验证 OIDC 用户生命周期。
- 不替代 `verify_ctas_quality.py` 的 CTAS、质量阻断、Schema/预览验证，也不覆盖 Workflow 内置模板。
- 不验证 Bedrock 诊断、反馈、UI、MCP、审计记录读回或通知；跨租户拒绝会走现有审计路径，但本脚本只断言 API 403。
- 扫描限制是 **post-query** 检查，不宣称预防扫描或精确成本限制。
- 不保证清理历史 WorkflowVersion、DolphinScheduler 定义或 Run；这些记录按审计语义保留。

## 静态检查

```bash
cd services/api
uv run --extra dev ruff check scripts
uv run --extra dev ruff format --check scripts/verify_alpha_p0.py
cd ../..
bash -n deploy/aws/verify-alpha-closure.sh
```

真实验证命令只能由主会话在目标环境执行；本任务交付时不得运行上述 live 命令。
