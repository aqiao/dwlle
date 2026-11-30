# T0080：Workflow 生命周期切片

状态：已实现待集成验收
日期：2026-11-30
分支：`feature/T0080-workflow-lifecycle`
基线：`4643ac1`

## 目标与范围

按 T0079 公共契约交付 Alpha P0 的 Workflow 生命周期后端切片：DS 定时管理、Run 重试、不可变版本回滚、Workflow/节点超时编译，以及 `trino-ctas-quality` 内置模板创建路径。

保持 dwlle WorkflowVersion 为定义事实来源，所有 DS 调用集中在 DS client，发布与回滚均单向编译。未实现质量规则内部扩展、DataAsset Schema/预览、日志/诊断、Web、部署或 AWS 实测。

## 完成内容

### 不可变回滚

- 新增 `POST /api/v1/workflows/{workflow_id}/rollback`，请求 `{ "target_version": 1 }`。
- 读取同一 Workflow 的历史定义，经既有组件/DAG 校验和单向编译器重新发布，创建新的 WorkflowVersion 和 DS workflow code；版本号为当前版本加一。
- 不修改历史 WorkflowVersion、历史 DS 映射或历史 Run，记录 `workflow.rollback` 审计。目标版本不存在返回 404。

### Run 重试

- 新增 `POST /api/v1/runs/{run_id}/retry`。
- 使用原 Run 的 WorkflowVersion 和 DS 映射创建新 Run，设置 `trigger_type=retry`、`attempt=原值+1`，启动新的 DS 实例。
- 原 Run 不可变；即使 Workflow 已发布更新版本，重试也不会切换到新版本。记录 `run.retry` 审计。

### 定时管理

- 新增 `PUT /api/v1/workflows/{workflow_id}/schedule`，请求 `{ "schedule": "0 0 6 * * ? *" }`，响应为更新后的 Workflow。
- DS client 按当前 WorkflowVersion 的 workflow code 查询既有 schedule：不存在则 POST 创建，存在则 PUT 更新，再置为 ONLINE，避免重复定时。
- `manual` 将 ONLINE schedule 置为 OFFLINE，不删除定义，也不影响手动运行。cron 使用 UTC，本地 `Workflow.schedule` 只在 DS 成功后保存。
- Workflow 和 Run 列表仅查询本地数据库，不读取 DS schedule 或同步 DS 运行状态。

### 超时编译

- `WorkflowDefinition.timeout_seconds` 编译为 DS workflow `timeout`，单位为秒。
- `WorkflowNode.timeout_seconds` 编译为 `timeoutFlag=OPEN`、`timeoutNotifyStrategy=FAILED` 和 DS task `timeout`。DS task 使用分钟，故只接受 60 的倍数；其他正值返回 422，未设置时保持原有 CLOSE/0 行为。

### 内置模板

- 新增 `POST /api/v1/workflow-templates/trino-ctas-quality/workflows`。
- 请求在普通 WorkflowCreate 字段上增加 `dataset_asset_id`、`source_table`、`target_table`、`column`。表名只接受一至三段简单 SQL 标识符，源表和目标表必须不同。
- 创建普通 draft Workflow，并返回 `{ "workflow": ..., "definition": ... }`；定义固定为 `trino_sql(ctas) → quality_check(quality)`，CTAS 声明目标 Dataset 输出，质量节点使用既有 `not_null` 契约。
- 模板创建不隐式发布、不直接调用 DS。调用方将返回的 definition 提交既有 publish API，随后可创建 Run。

## T0080 交付说明

### 验收标准核对

- [x] 回滚产生新不可变版本和新 DS 映射 —— `uv run pytest tests/test_scenarios_workflows.py -q`；`test_rollback_creates_new_immutable_version_and_ds_mapping` 验证 v1/v2 后回滚到 v1 得到 v3/code 1003，v1/v2 定义及 code 1001/1002 不变，未知版本返回 404。
- [x] 重试保持原版本并递增 attempt —— `uv run pytest tests/test_runs.py tests/test_run_execution.py -q`；`test_retry_uses_original_version_and_increments_attempt` 验证发布 v2 后重试 v1 Run 仍使用 v1，新 Run 为 retry/attempt 2，再次重试为 attempt 3，历史 Run 不变。
- [x] DS client 管理定时及 manual 停用 —— `uv run pytest tests/test_dolphinscheduler_client.py tests/test_scenarios_workflows.py -q`；覆盖 schedule 查询、创建、PUT 更新、ONLINE/OFFLINE、cron/UTC 表单和 API 持久化。
- [x] Workflow/节点超时编译 —— `uv run pytest tests/test_dolphinscheduler_compiler.py tests/test_dolphinscheduler_client.py -q`；验证 workflow 600 秒、节点 300 秒转换为 5 分钟、FAILED 策略及非整分钟拒绝。
- [x] 内置 CTAS → 质量检查创建路径 —— `uv run pytest tests/test_scenarios_workflows.py -q`；`test_trino_ctas_quality_template_creates_publishable_workflow` 覆盖模板创建 draft、两节点定义、既有发布、DS 映射及手动 Run 创建。
- [x] 列表端点不发起长 DS 调用 —— `test_list_endpoints_do_not_call_ds` 将 DS schedule/status 方法替换为直接失败的 fake，Workflow 和 Run 列表仍返回 200。
- [x] 保持单向编译及既有 API —— 回滚和模板发布均复用既有 compiler/client；未增加 DS 定义反向读取或同步，既有创建、发布、运行、同步接口保持不变。
- [x] Python 完整质量门禁 —— 在 `services/api` 执行 `uv run ruff check . && uv run mypy app && uv run pytest`：ruff `All checks passed!`；mypy `Success: no issues found in 48 source files`；pytest `101 passed, 1 warning in 4.19s`，总覆盖率 91%。唯一警告为既有 Starlette TestClient/httpx 弃用提示。
- [ ] 真实 DS/Trino 集成验收 —— 按任务约束未访问 AWS 或真实引擎，所有外部执行为 fake/mocked；真实 schedule API 权限与状态、cron 触发、超时终止、CTAS 目标表和质量失败阻断仍需集成负责人实测。

### 偏离任务说明之处

- DS task timeout 只支持分钟，因此节点 `timeout_seconds` 限定为 60 的倍数，不做向上取整而延长用户声明的超时。
- 模板路径返回 draft Workflow 和定义，不隐式发布；发布仍走既有 API，避免绕过既有校验、审计和环境绑定。

### 发现的问题 / 需要设计方决定的事

- 当前 schedule 绑定到具体 DS workflow code。发布或回滚产生新 code 后，需要再次调用 schedule PUT 将 cron 应用到新 current version；旧 code 的 schedule 自动迁移/对账不在 T0079 契约中，集成验收不得假设已自动迁移。
- DS schedule 的查询/写入与本地数据库不是分布式事务；DS 失败时本地不保存新值，但真实部分成功场景仍需对账。既有发布/运行也存在 DS 侧孤儿资源风险，本任务未引入新的事务框架。
- 模板 CTAS 使用 `CREATE TABLE ... AS SELECT ...`，未扩展为重复运行幂等语义；重复执行、真实 Iceberg 权限和表已存在行为需总集成任务验证。
- 未修改数据库列或引入迁移；新增超时只保存在 WorkflowVersion JSON 中，schedule 继续使用既有 Workflow 字段。
