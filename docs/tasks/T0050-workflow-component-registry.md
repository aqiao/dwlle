# T0050：Workflow 组件注册表与 Trino 查询服务

状态：已实现待集成验收  
日期：2026-11-27  
分支：`feature/T0050-workflow-trino`

## 目标与范围

按 T0069 冻结的最小 Alpha 闭环契约，交付 `trino_sql`、`quality_check` 两类 Workflow 节点、发布时共享参数与 DAG 校验，以及受权限、语句类型、超时和结果行数限制的 Trino 交互查询 API。原 Alpha 计划中的完整 SQL/CTAS 验收范围以 T0069 的压缩范围为准。

## 完成内容

### Workflow 与组件注册表

- `COMPONENT_REGISTRY` 仅注册 `trino_sql`、`quality_check`，提供组件版本、Trino 引擎要求、参数 JSON Schema 和输入输出约束。
- `WorkflowNode` 增加 `name`、`inputs`、`outputs`；未提供 `name` 时回退为节点 ID，未提供输入输出时回退为空列表。
- `trino_sql` 校验非空 `sql` 和可选 `output_asset_id`，最多声明一个输出；显式输出必须与 `output_asset_id` 一致。
- `quality_check` 仅接受 `rule=not_null`，要求一个与 `dataset_asset_id` 一致的 Dataset 输入且无输出。
- 参数模型拒绝未知字段。发布沿用 `POST /api/v1/workflows/{workflow_id}/publish`，在持久化版本前执行组件参数、输入输出、节点 ID、边引用、自环和 DAG 环校验。
- `build_not_null_sql(table_name, column)` 在 DS 编译器解析出物理表名后生成 Trino 非空检查 SQL，返回 `not_null_violations` 计数；本任务不读取或修改 DataAsset。
- 未创建或存储任何 `LineageEdge`。

### Trino 查询

- 新增 `POST /api/v1/queries` 和 `GET /api/v1/queries?workspace_id=...`。
- 执行查询要求 Workspace Developer 及以上角色；历史查询要求 Viewer 及以上角色。Workspace 和 Tenant 权限沿用统一 `AuthorizationService`，执行结果写入审计。
- 仅允许单条 `SELECT`/`WITH ... SELECT`，允许末尾分号，拒绝写操作、多语句、非 SELECT 的 WITH 终止语句和不完整字符串/注释/括号。校验在网络调用前完成，CTAS 不作为交互能力开放。
- `max_rows` 默认 100，允许 1～1000；Trino 分页读取和 QueryService 两层均限制实际返回行数。达到上限且仍有 `nextUri` 时，客户端发送 best-effort DELETE 取消后续执行。
- 客户端使用 Python 标准库 HTTP，设置本地绝对超时和 `X-Trino-Statement-Timeout`，集中处理 HTTP、连接、协议、引擎错误及超时。
- 引擎错误仅返回安全错误名和错误码；连接异常不返回主机、堆栈或底层连接信息。不可用和超时明确返回 `status=failed` 与非空 `error_summary`，不伪造列或行。
- 成功和失败记录均保存在当前应用进程的 Workspace 隔离历史中。响应包含冻结契约要求的 `query_id/status/columns/rows/row_count/error_summary/elapsed_ms` 字段。
- 新增配置：`DWLLE_TRINO_BASE_URL`、`DWLLE_TRINO_USER`、`DWLLE_TRINO_CATALOG`、`DWLLE_TRINO_SCHEMA`、`DWLLE_TRINO_TIMEOUT_SECONDS`。默认未配置引擎时明确失败；超时默认 30 秒，可配置范围为 1～300 秒。

## 验收标准核对

- [x] 仅两类节点、共享参数 Schema、输入输出及 DAG 校验 —— `tests/test_components.py`、`tests/test_scenarios_workflows.py` 覆盖合法发布、非法参数、规则、资产引用、未知类型和环。
- [x] WorkflowNode 新字段与兼容回退 —— `test_node_name_defaults_to_id_for_compatibility` 验证缺省行为。
- [x] 仅 `not_null` 且生成 Trino SQL —— `test_quality_rejects_unsupported_rule`、`test_not_null_rule_builds_trino_sql` 验证。
- [x] 查询路径、单条只读 SQL、默认/最大行数与实际截断 —— `tests/test_query_validation.py`、`tests/test_queries.py` 验证写操作、多语句、0/1001 行拒绝和实际两行截断。
- [x] 超时、分页、历史、权限和显式引擎错误 —— `tests/test_trino_client.py` 使用 fake HTTP 覆盖 `nextUri`、取消、超时及脱敏；`tests/test_queries.py` 使用 fake client 覆盖历史、Viewer/Tenant 隔离、不可用和未配置引擎。
- [x] Python 工程质量门禁 —— 在 `services/api` 执行 `uv run ruff check . && uv run mypy app && uv run pytest`：ruff 通过，mypy strict 通过，`61 passed`，总覆盖率 92%。
- [ ] 真实 dev-global Trino 查询 —— 按并行边界不在 subagent 中访问 AWS 或真实引擎，留待集成负责人验证。

## 偏离任务说明之处

- 按 T0069，交互 CTAS、唯一/行数阈值/新鲜度规则、完整 SQL 历史界面、扫描量配额和真实引擎验收均不在本次交付。CTAS 仍可作为 `trino_sql` Workflow 定义由 DS 编译器处理，但查询 API 会拒绝。
- 查询历史为契约允许的进程内实现，应用重启或副本切换后不可恢复；未新增数据库表。
- 当前 SQL 词法校验不依赖未安装的 sqlglot，仅负责 API 安全边界，不替代 Trino 的完整方言语法检查。
- 注册表声明 Dataset 输入输出类型，但本任务不查询 DataAsset 以校验 ID 是否存在或其实际类型，避免越界修改资产方向；端到端集成需验证资产绑定。

## 集成注意事项

- Agent A 可在 `WorkflowService.publish` 的组件/DAG 校验之后接入单向 DS 编译，并自行增加 `external_workflow_code`；本任务未修改版本模型或发布响应的该扩展字段。
- DS 编译器需先从 DataAssetBinding 得到物理表，再调用 `build_not_null_sql`，不得把 `dataset_asset_id` 直接当作物理表名。
- 部署必须显式配置 Trino 地址。当前环境字段用于请求标签，所有环境共用一个已配置客户端；若不同 Environment 对应不同数据平面，集成时需补充路由配置。
- 未合并、变基、推送、部署或访问 AWS；未修改 DataAsset、DS client/run/diagnosis 或 `web/`。
