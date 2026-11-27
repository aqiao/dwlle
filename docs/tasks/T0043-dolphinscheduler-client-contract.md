# T0043：DolphinScheduler Client、最小单向编译与运行诊断

状态：已实现待验收
日期：2026-11-27

## 目标与范围

按 T0069 冻结契约交付最小 DS 执行路径，不代表 Alpha 原计划全部 P0 已完成：

- DolphinScheduler 3.4.3 client：API Token 认证、请求超时、HTTP/业务/解析错误和不可用错误。
- 仅支持 `trino_sql`、`quality_check` 的 WorkflowVersion → DS 单向编译，不读取或反向同步 DS 定义。
- 在 WorkflowVersion 持久化 `external_workflow_code`，发布响应和版本查询返回该映射。
- 通过 DS 创建手动 Run，提供 `POST /api/v1/runs/{run_id}/sync`，状态保持 `queued|running|succeeded|failed|cancelled`。
- 提供 `GET /api/v1/runs/{run_id}/diagnosis`，返回规则分类、脱敏证据和固定只读建议，不调用模型。
- 所有外部 DS HTTP 调用集中在 `app/clients/dolphinscheduler.py`，未新增第三方依赖。

## DS 3.4.3 契约

client 使用 3.4.3 的 `workflow-definition`、`workflow-instances` 和 `executors/start-workflow-instance` API。创建任务前调用 `task-definition/gen-task-codes`，创建工作流后显式 release 为 `ONLINE`。写接口使用 form 编码，认证使用 `token` 请求头。手动运行使用 `failureStrategy=END`，使质量检查失败阻断下游。

配置项见 `services/api/README.md`。配置缺失或 DS 不可用返回 503，DS 拒绝请求或响应不符合契约返回 502；不会返回伪造成功结果。启动 DS 失败时已创建的本地 Run 会保存为 `failed` 且不填写外部实例 ID。

## 规则诊断

仅 failed Run 可诊断。响应固定包含 `summary`、`category`、`evidence`、`suggestions`、`source`，其中 `category=execution_error`、`source=rule`。同步保存错误摘要前和返回证据前均清理常见密码、Token、Bearer 凭据及 URL userinfo，并压缩空白、限制长度。

## T0043 交付说明

### 完成内容

- 新增标准库 `urllib` DS client、可注入 Gateway Protocol、3.4.3 请求与状态映射契约测试。
- 新增独立编译器：Trino SQL task 参数、DS task/relation/location 生成，以及 `not_null` 的失败型 Trino SQL。
- 新增 WorkflowVersion 外部 code 字段、发布接线、真实手动启动、状态同步、同步审计和规则诊断 API。
- 测试默认注入内存 fake client；覆盖认证头、超时、传输/业务错误、编译、映射持久化、状态同步、租户隔离、脱敏和 DS 不可用。

### 验收标准核对

- [x] DS client 版本、认证、错误与超时契约测试 —— `cd services/api && uv run pytest`：41 passed；覆盖 3.4.3 路径、Token、2.5 秒注入超时、认证/传输/业务错误。
- [x] 两类节点单向编译及持久化映射 —— 同一命令的编译器和 API 测试通过；响应及版本列表均断言 `external_workflow_code=1001`；代码中无 DS 定义读取或反向同步。
- [x] 手动运行和状态同步 —— 同一命令覆盖实例 ID 保存、queued/running/succeeded/failed/cancelled 映射、失败同步及跨租户拒绝。
- [x] 规则脱敏诊断 —— 同一命令验证响应字段集合、规则来源、建议和敏感值不出现在 Run 同步或诊断响应中。
- [x] 外部引擎不可用明确失败 —— 同一命令验证启动返回 503、Run 为 failed 且无外部实例 ID。
- [x] Python 质量门禁 —— `uv run ruff check .` 通过；`uv run mypy app` 对 37 个源文件无错误；`uv run pytest` 为 41 passed、总覆盖率 90%。
- [ ] 真实 DS 权限和日志证据 —— 本任务按并行边界未访问 AWS 或真实 dev-global，外部调用全部 fake/mocked；需集成负责人后续实测。

### 偏离任务说明之处

- 当前基线没有 DataAssetBinding 实现。编译器已提供 `quality_table_resolver`，也接受额外的 `config.table` 并生成严格 `not_null` SQL；冻结示例中只有 `dataset_asset_id` 时，集成方必须把当前 Environment 的 catalog/database/table 绑定接入 resolver，否则发布返回 422，不生成占位 SQL。
- 项目当前只有 `Base.metadata.create_all`，没有迁移框架。新数据库会创建 `external_workflow_code` 列；既有数据库在集成部署前必须补充等价的 `BIGINT NULL` 列及唯一约束迁移，本分支未擅自新增迁移体系。
- 未实现定时调度、重试、回滚、完整任务日志、Bedrock 诊断、反馈或完整 Alpha P0。

### 发现的问题 / 需要设计方决定的事

- DS 项目、服务账号 Token 和 Trino 数据源需要部署/集成任务创建并注入 API；现有 DS manifest 只覆盖引擎本身，不包含这些资源的引导。
- DS 启动与本地数据库不是分布式事务：本地先保存 queued，再启动 DS，启动异常会明确落为 failed；数据库异常仍可能产生 DS 侧孤儿实例，生产化需另行设计对账任务。
- 真实 DS 3.4.3 的 SQL task 参数兼容性、Trino 数据源权限及端到端质量失败阻断仍需在 dev-global 验证，不能由 fake 测试替代。
