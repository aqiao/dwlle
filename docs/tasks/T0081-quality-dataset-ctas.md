# T0081：质量规则、Dataset Schema/预览与 CTAS 验收支持

状态：已实现待验收
日期：2026-11-30
基线：`4643ac1`
分支：`feature/T0081-quality-dataset-ctas`

## 完成内容

- `quality_check.config` 按 T0079 统一契约支持 `not_null`、`unique`、`row_count`、`freshness`。校验 Dataset 输入、规则必填字段、非负行数阈值、正新鲜度窗口和简单 SQL 标识符。
- 四类规则编译为 Trino 聚合 SQL；违规分支执行字符串到 INTEGER 的非法转换，使 DS SQL 任务实际失败，而不是只返回违规计数。物理表和列名使用双引号引用。
- 新增 dwlle 权威 `QualityResult` 表、幂等写入服务和 `GET /api/v1/runs/{run_id}/quality-results`。结果关联 Run、发布版本中的节点、规则和 Dataset；写入前核对节点确属该 Run 锁定的 WorkflowVersion。
- DS 质量任务名携带内部节点/规则标识。DS client 在终态 Run 同步时读取 task instance 的真实任务状态，分别持久化 passed/failed，不从 Workflow 总状态推断质量结果。Viewer 及以上可读取结果，跨 Workspace/Tenant 仍由原 RBAC 拦截。
- 新增 Dataset `schema`、`preview` 端点，响应字段与 T0079 一致。Schema 从 Trino `information_schema.columns` 读取真实类型和 nullability；预览只执行单条 `SELECT * ... LIMIT`，默认 100、最大 1000，并同时限制 client 返回行数。
- 新增 `TrinoReadOnlyClient` 包装器。Dataset 复用现有 DataAssetBinding、Environment 和 Workspace RBAC，拒绝非 Dataset、不完整绑定及不安全物理标识。
- Workflow `trino_sql` 明确接受 SELECT/WITH 或单条 CTAS，拒绝其他写操作和多语句。交互查询仍只接受 SELECT/WITH，CTAS 回归测试确认原行为未放开。
- 新增 `scripts/verify_ctas_quality.py`：创建带 NULL 的新 Iceberg 表，发布并运行 `CTAS → not_null → downstream`，检查 Run 失败、质量结果、Schema 和预览。脚本不删除新表，便于核查。

## 验收标准核对

- [x] 四类质量规则及字段契约 —— `uv run pytest tests/test_quality.py tests/test_components.py -q --no-cov`；覆盖四种 SQL 谓词、缺字段、非法阈值/窗口和布尔 Dataset ID。
- [x] 违规使 DS 任务失败并阻断下游 —— `uv run pytest tests/test_dolphinscheduler_compiler.py tests/test_query_validation.py -q --no-cov`；SQL 含失败 CAST，DAG 保持 `CTAS → quality → downstream`，DS client 继续使用 `failureStrategy=END`。真实下游未运行仍需实测脚本确认。
- [x] dwlle 权威 QualityResult 关联 Run/节点/规则 —— `uv run pytest tests/test_quality.py tests/test_dolphinscheduler_client.py -q --no-cov`；覆盖幂等持久化、发布版本匹配、RBAC、DS task instance 状态映射及 Run sync 写入。
- [x] Dataset Schema/预览契约、完整环境绑定、严格标识、RBAC 和行限制 —— `uv run pytest tests/test_dataset.py -q --no-cov`；覆盖真实 nullability 映射、SELECT/LIMIT、默认依赖、0/1001 拒绝、Viewer、跨租户和注入标识。
- [x] Workflow CTAS 且交互 SELECT-only 不变 —— `uv run pytest tests/test_query_validation.py tests/test_queries.py -q --no-cov`；CTAS 仅在 Workflow 校验中放行，交互 CTAS/写操作仍拒绝。
- [x] CTAS/质量失败验证辅助 —— `scripts/verify_ctas_quality.py` 已提供；编译器测试覆盖新表 SQL、失败质量节点和下游依赖。
- [x] Python 全量门禁 —— 在 `services/api` 执行 `uv run ruff check . && uv run mypy app && uv run pytest`：ruff 通过；strict mypy 对 52 个源码文件无错误；120 tests passed，覆盖率 91%。唯一警告为 FastAPI TestClient 的 StarletteDeprecationWarning，与本次功能无关。
- [ ] 真实 Iceberg CTAS、DS 质量失败阻断和结果回读 —— 本任务未访问 AWS，也未启动本地 DS/Trino，未执行实测脚本，不宣称真实验收通过。

## 实测命令

```bash
cd services/api
uv run python scripts/verify_ctas_quality.py \
  --base-url http://127.0.0.1:18081 \
  --token "$ACCESS_TOKEN" \
  --catalog polaris \
  --schema demo
```

成功输出包含新表全名、失败 Run、failed QualityResult、Schema 和预览。若 CTAS、质量任务、结果持久化或读取任一步骤不符合契约，脚本以非零状态退出。

## 偏离任务说明之处

无代码范围偏离；未修改 schedule/retry/version 生命周期、DataSource secrets/quotas、日志/Bedrock、Web 或 AWS。Run sync 仅增加质量结果持久化。

## 剩余限制与集成注意事项

- 真实 DS 3.4.3 task instance API、Iceberg Catalog 和 Trino 失败语义只有 fake/契约测试证据，必须由上述脚本在集成环境复验。
- DS task instance 当前一次读取最多 1000 条；Alpha 简单 DAG 足够，更大 DAG 需要分页。
- DS 任务状态只提供通过/失败，`violation_count`、`observed_value` 当前为空；模型字段和内部写入服务已支持执行侧后续补充真实观测值，不从总 Run 状态伪造。
- 新 `quality_results` 表由现有 `Base.metadata.create_all` 初始化；既有 PostgreSQL 环境需随 API 启动建表后再验证 Run sync。
