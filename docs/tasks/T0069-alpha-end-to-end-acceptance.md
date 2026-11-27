# T0069：Alpha 最小闭环集成与端到端验收

状态：进行中
日期：2026-11-27

## 目标

在 2026-12-01 前，基于现有 dev-global 数据平面交付最小可演示闭环，并用自动化测试和真实主链路证据明确已实现与未验收范围。

用户已确认本任务采用压缩范围，不代表 Alpha 原计划全部 P0 已完成。所有缩减项必须在 T0070 中逐项交接，不得宣称通过完整 Alpha 验收。

## 最小闭环

1. 使用既有 OIDC/RBAC 登录并选择 Workspace。
2. 创建 DataSourceAsset/DatasetAsset，并在 development/test/production 之间保存独立 DataAssetBinding 和 SecretRef。
3. 创建仅包含 `trino_sql`、`quality_check` 节点的 Workflow，校验 DAG 并发布不可变版本。
4. 将 WorkflowVersion 单向编译到 DolphinScheduler，保存版本映射并手动运行。
5. 从 DS 同步 Run 状态；失败时提供不调用模型的规则错误摘要和证据。
6. 通过 dwlle API 执行 Trino SELECT，应用超时和结果行数限制并返回结果网格。
7. 两个 Tenant 的 Workspace、DataAsset、Workflow 和 Run 默认隔离。
8. 复用现有 dev-global 环境验证真实 DS/Trino 主链路；双分区仅 synth，不实测中国区。

## 明确不在本次闭环

- DataSource 真实连接测试、定时调度、版本回滚、完整受控日志。
- 唯一/行数阈值/新鲜度质量规则；本次仅实现 `not_null`。
- Dataset 数据预览、内置模板市场、完整 SQL 历史界面。
- Bedrock 诊断、诊断反馈、完整配额、监控告警、恢复矩阵和干净账号重复部署。
- SeaTunnel 产品化、Polaris 管理界面、OpenMetadata、MCP 和其他 Beta 范围。

## 并行边界与分支

集成分支：`feature/T0069-alpha-end-to-end-acceptance`。

| 方向 | 分支 | 所有范围 |
|---|---|---|
| DS 执行 | `feature/T0043-ds-client-compiler` | DS client、编译器、WorkflowVersion 映射、Run 同步、规则诊断 |
| 资产绑定 | `feature/T0044-asset-bindings` | Environment 上下文、DataAsset、DataAssetBinding、SecretRef、隔离测试 |
| Workflow/Trino | `feature/T0050-workflow-trino` | Workflow Schema/注册表、Trino 查询、查询限制、not_null 规则 |
| 前端 | `feature/T0059-ui-integration` | `web/` 下真实 API 集成和最小主链路页面 |

各方向只修改自己的所有范围。公共契约冲突由集成分支处理，不在 subagent 中合并其他分支或操作 AWS。

## 冻结接口契约

### WorkflowDefinition

```json
{
  "nodes": [
    {
      "id": "sql-1",
      "type": "trino_sql",
      "name": "转换订单",
      "config": {"sql": "SELECT 1 AS id", "output_asset_id": null},
      "inputs": [],
      "outputs": []
    },
    {
      "id": "quality-1",
      "type": "quality_check",
      "name": "主键非空",
      "config": {"rule": "not_null", "dataset_asset_id": 1, "column": "id"},
      "inputs": [1],
      "outputs": []
    }
  ],
  "edges": [{"source": "sql-1", "target": "quality-1"}]
}
```

- 仅接受 `trino_sql` 和 `quality_check`。
- `inputs`/`outputs` 为 DataAsset 整数 ID；本次不生成或存储 LineageEdge。
- 发布继续调用 `POST /api/v1/workflows/{workflow_id}/publish`。
- 发布后返回的 WorkflowVersion 增加可选 `external_workflow_code` 字段；不反向读取 DS 定义。

### DataAsset 与环境绑定

- `GET/POST /api/v1/dataassets`，列表必须传 `workspace_id`。
- `GET /api/v1/dataassets/{asset_id}`。
- `PUT /api/v1/dataassets/{asset_id}/bindings/{environment}`，`environment` 为 `development|test|production`。
- `GET /api/v1/dataassets/{asset_id}/bindings`。

```json
{
  "workspace_id": 1,
  "asset_key": "orders",
  "name": "订单数据集",
  "asset_type": "dataset",
  "description": "",
  "owner": "",
  "tags": [],
  "config": {}
}
```

```json
{
  "secret_ref": "dwlle/test/orders",
  "catalog": "iceberg",
  "database_name": "curated",
  "table_name": "orders",
  "connection_config": {"host": "trino", "port": 8080}
}
```

- `asset_type` 为 `datasource|dataset|file`；`file` 仅保留类型，创建返回 422。
- SecretRef 只保存引用；任何 API、日志、审计和测试断言不得包含明文密码。
- 同一 DataAsset 的每个 Environment 至多一个 Binding，PUT 幂等。

### Trino 查询

- `POST /api/v1/queries`；`GET /api/v1/queries?workspace_id=1` 返回本次进程可获得的查询历史。

```json
{
  "workspace_id": 1,
  "environment": "development",
  "sql": "SELECT 1 AS id",
  "max_rows": 100
}
```

```json
{
  "query_id": "local-or-trino-id",
  "status": "succeeded",
  "columns": [{"name": "id", "type": "integer"}],
  "rows": [[1]],
  "row_count": 1,
  "error_summary": "",
  "elapsed_ms": 12
}
```

- 交互查询只允许单条 SELECT/WITH；拒绝多语句和写操作。
- `max_rows` 默认 100、最大 1000；服务端必须限制实际返回行数并设置超时。
- 失败使用统一错误响应或 `status=failed`，不得把异常堆栈和敏感连接信息直接返回浏览器。

### Run 与规则诊断

- 保持现有 `POST /api/v1/workflows/{workflow_id}/runs`。
- `POST /api/v1/runs/{run_id}/sync` 从 DS 查询并更新状态。
- Run 状态沿用 `queued|running|succeeded|failed|cancelled`。
- `GET /api/v1/runs/{run_id}/diagnosis` 返回：

```json
{
  "summary": "DS 执行失败：连接或 SQL 错误",
  "category": "execution_error",
  "evidence": ["脱敏后的错误摘要"],
  "suggestions": ["检查 SQL、DataAssetBinding 和数据平面连接"],
  "source": "rule"
}
```

- DS client 是唯一直接访问 DS 的模块；Trino client 是唯一直接访问 Trino 的模块。
- 外部引擎不可用时，API 返回明确错误，不以伪造成功结果通过测试。

## 工程质量门禁

每个后端方向至少执行：

```bash
cd services/api
uv run ruff check .
uv run mypy app
uv run pytest
```

前端执行：

```bash
cd web
npm run build
npm run typecheck
npm run lint
npm test
```

集成后执行 infra build/lint/test、双分区 synth 和 ARN 字面量检查，并运行覆盖主链路的真实调用。所有外部引擎测试默认使用 fake client，真实 dev-global 验证由集成负责人串行执行。

## T0069 交付说明

待集成完成后填写。
