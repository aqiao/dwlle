# T0044：DataAsset 与 Environment 绑定最小闭环

状态：已实现待验收
日期：2026-11-27
分支：`feature/T0044-asset-bindings`

## T0044 交付说明

### 完成内容

本次按 T0069 冻结契约交付资产绑定最小范围，不宣称完成原 Alpha 计划中 Tenant、Workspace、Environment 的全部能力建设。

- 新增统一 `DataAsset` 模型，支持 `datasource` 和 `dataset`，统一整数资产 ID、Workspace 归属、名称、负责人、标签及类型配置；`file` 仅保留类型，创建返回 422。
- 新增 `DataAssetBinding`，通过 `(asset_id, environment)` 数据库唯一约束保证每个资产在每个 Environment 至多一个绑定。
- Environment 使用既有 `development`、`test`、`production` 三值上下文，不新增独立环境管理子系统。
- `SecretRef` 以 `secret_ref` 字符串引用保存，不保存或读取密钥本体。资产 `config` 和绑定 `connection_config` 拒绝密码、令牌等内联凭据字段。
- 实现冻结的公共 REST 接口：
  - `GET/POST /api/v1/dataassets`，列表强制要求 `workspace_id`；
  - `GET /api/v1/dataassets/{asset_id}`；
  - `PUT /api/v1/dataassets/{asset_id}/bindings/{environment}`；
  - `GET /api/v1/dataassets/{asset_id}/bindings`。
- 绑定 PUT 对同一 Environment 重复执行时更新同一条记录，不产生重复绑定；development、test、production 的引用和物理配置分别保存。
- 复用既有 Workspace RBAC：Viewer 可读，Developer 及以上可创建资产和写绑定；跨 Tenant、同 Tenant 跨 Workspace 默认隔离，拒绝访问沿用 `workspace.access` 拒绝审计。
- 写操作记录 `data_asset.create` 和 `data_asset.binding.upsert` 成功审计，仅包含 Tenant、Workspace、资源类型和资源 ID，不记录绑定配置或密钥引用内容。
- 保持既有 Workspace API 字段与行为不变，仅在应用入口注册资产路由，在 `init_db` 注册新模型。

### 验收标准核对

- [x] DataSource/Dataset 统一模型与冻结 REST 路径 —— `tests/test_data_assets.py` 覆盖创建、列表、详情及统一整数 ID；完整测试 31 项通过。
- [x] File 仅预留且创建返回 422 —— `test_file_asset_is_reserved` 通过。
- [x] Environment 三值、绑定独立且 PUT 幂等 —— `test_binding_put_is_idempotent_and_environments_are_independent` 验证三类 Environment、重复 PUT 返回同一绑定 ID、数据库仅有三条对应记录及非法 Environment 返回 422。
- [x] SecretRef 仅作为引用且无明文凭据配置 —— 模型仅有 `secret_ref` 引用字段；`test_inline_credential_fields_are_rejected_without_persisting_config` 验证资产和绑定内联凭据字段返回 422 且不持久化。
- [x] Workspace 权限与写审计 —— `test_viewer_can_read_but_cannot_write_assets_or_bindings`、`test_successful_asset_writes_are_audited` 通过。
- [x] 两 Tenant 与跨 Workspace 隔离 —— `test_two_tenant_data_asset_isolation`、`test_same_tenant_cross_workspace_isolation` 覆盖列表、详情、绑定读取和写入，越权均返回 403。
- [x] Python 质量门禁 —— 在 `services/api` 执行 `uv sync --locked --extra dev && uv run ruff check . && uv run mypy app && uv run pytest`：Ruff 全部通过；mypy strict 对 35 个源文件无问题；pytest 31 项通过，总覆盖率 93%。仅有一条现有 FastAPI TestClient 的 Starlette 弃用警告，不影响结果。

### 偏离任务说明之处

- 原 Alpha 计划中的 T0044/T0045/T0046 范围由本次 T0069 最小闭环压缩合并交付；本次不补建完整 Environment 管理、InfrastructureBinding 或 Secrets Manager 适配器。
- `secret_ref` 当前只是持久化引用，不验证外部密钥是否真实存在，也不执行密钥读取。
- 按冻结契约，不实现 DataSource 真实连接测试、Dataset Schema/预览、File 实装、血缘或 LineageEdge 存储。
- 持久化沿用项目现有 `Base.metadata.create_all` 初始化方式，未新增独立数据库迁移框架。

### 发现的问题 / 需要设计方决定的事

- 集成方在合并其他并行分支时，需要保留 `app/main.py` 中的 DataAsset 路由注册及 `app/db.py` 中的模型注册，并由 Workflow/Trino 方向按整数 `asset_id` 和 Environment 读取绑定。
- 真实 dev-global 的 Secrets Manager、DS、Trino 和 AWS 验证不属于本分支，未执行；后续集成验收不得以本次 fake/local API 测试替代真实主链路证据。
