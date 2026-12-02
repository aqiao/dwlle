# T0079：Alpha 原 P0 剩余能力集成

状态：已完成（限制与未通过项见 T0070）
日期：2026-11-30
上一验收：[T0070 最小闭环报告](T0070-alpha-acceptance-report.md)

## 目标

完成 T0070 所列 Alpha 原 P0 剩余能力，并在真实 dev-global 复验标准部署、CTAS、第二租户隔离、恢复矩阵和完整主链路。Beta、生产 HA、中国区实测、OpenMetadata、Polaris 产品化和 MCP 不在本任务范围。

## 并行边界

| 方向 | 建议分支 | 范围 |
|---|---|---|
| Workflow 生命周期 | `feature/T0080-workflow-lifecycle` | 定时、重试、超时、版本回滚、内置模板及测试 |
| 质量与 Dataset | `feature/T0081-quality-dataset-ctas` | unique/row_count/freshness、Schema/预览、CTAS 验证支持 |
| DataSource 与配额 | `feature/T0082-datasource-resource-guardrails` | Secrets Manager 适配、连接测试、并发/查询/扫描/结果配额 |
| 日志与诊断 | `feature/T0083-logs-bedrock-diagnosis` | 受控任务日志、诊断上下文、Bedrock、规则降级和反馈 |
| 主会话 | `feature/T0079-alpha-p0-completion` | 标准部署、真实第二租户、监控成本、恢复矩阵、手册和总验收 |

各方向只修改自己负责的模块，公共契约冲突由主会话处理。不得合并其他分支、推送、操作 AWS 或将 fake 结果描述为真实验收。

## 公共契约

### Workflow 生命周期

- `POST /api/v1/workflows/{workflow_id}/rollback`，请求 `{ "target_version": 1 }`。必须基于历史定义创建新的不可变版本和新的 DS 映射，不修改旧版本。
- `PUT /api/v1/workflows/{workflow_id}/schedule`，请求 `{ "schedule": "0 0 6 * * ? *" }`；`manual` 表示停用。调度由 DS client 管理，dwlle 保存定义。
- `POST /api/v1/runs/{run_id}/retry`，基于原 WorkflowVersion 创建 `trigger_type=retry`、`attempt=原值+1` 的新 Run，不覆盖历史 Run。
- Workflow/节点超时编译为 DS 可执行配置，长任务不得阻塞状态列表 API。
- 内置模板固定为 `trino-ctas-quality`，只包含 CTAS Trino SQL 与质量检查，可从模板创建普通 Workflow。

### 质量规则

`quality_check.config` 使用统一字段：

```json
{
  "rule": "not_null|unique|row_count|freshness",
  "dataset_asset_id": 1,
  "column": "id",
  "threshold": 0,
  "lookback_seconds": 86400
}
```

- not_null/unique 要求 `column`；row_count 不要求 `column`，`threshold` 为允许的最小行数；freshness 要求 timestamp 列和 `lookback_seconds`。
- 规则生成 Trino SQL，违规时必须让 DS 任务失败，不能只返回违规计数。
- 质量结果仍以 dwlle 为权威，写入 QualityResult 并关联 Run/节点/规则，不引入第二权威存储。

### Dataset Schema 与预览

- `GET /api/v1/dataassets/{asset_id}/schema?environment=development` 返回 `{ "columns": [{"name":"id","type":"integer","nullable":true}] }`。
- `GET /api/v1/dataassets/{asset_id}/preview?environment=development&limit=100` 返回 `{ "columns": [...], "rows": [[1]], "row_count": 1 }`。
- 仅允许当前 Workspace 的 Dataset 和完整环境绑定；物理标识严格校验，preview 为只读 SELECT，limit 默认 100、最大 1000。

### DataSource 与配额

- `POST /api/v1/dataassets/{asset_id}/connection-test?environment=development` 返回 `{ "status":"succeeded|failed", "summary":"..." }`，失败不得返回密码、Token 或底层连接串。
- SecretRef 通过窄 `SecretProvider` 接口解析，AWS 实现只调用 Secrets Manager；测试使用 fake，日志和审计不含密钥本体。
- Workspace 配额至少包含 `max_concurrent_runs`、`query_timeout_seconds`、`max_result_rows`、`max_scan_bytes`。Admin 才可修改；默认值必须安全。
- 创建 Run 前检查 Workspace 活跃 Run 并发；查询分别限制超时和返回行数。扫描量使用 Trino 可获得的资源组/会话能力或执行后统计，不能伪造精确预防能力；无法实现硬限制时必须在交付说明明确。

### 受控日志与诊断

- `GET /api/v1/runs/{run_id}/logs` 返回脱敏的节点日志条目，Viewer 及以上可读，不允许浏览器直接访问 DS。
- `GET /api/v1/runs/{run_id}/diagnosis` 保留原响应，增加可空 `model_provider`、`evidence_references` 和 `feedback` 字段时保持向后兼容。
- `PUT /api/v1/runs/{run_id}/diagnosis/feedback`，请求 `{ "helpful": true }`，Viewer 可提交自己的反馈；模型不可用时仍返回规则摘要。
- Bedrock 只读，最多三个根因候选，每个候选必须有证据引用；不得自动修改 Workflow、重启、扩容或执行 SQL 修复。发送模型前必须脱敏。

## 真实验收要求

1. 标准 `deploy-data-plane.sh` 完整执行成功，不能只做定向 patch。
2. CTAS 生成新 Iceberg 表，质量失败阻断下游，Schema/预览可读取。
3. 第二真实 OIDC 用户/租户越权全部被拒并留审计。
4. 真实超时、并发、结果和可实现的扫描限制分别触发；未实现项明确列出。
5. 产品 RDS、DS、Keycloak、后台 Catalog、S3 CTAS 数据按恢复矩阵实测；内存 Polaris 不得宣称持久化恢复。
6. 全部门禁和原 Alpha 第 7 节适用项通过后，才能更新 T0070 的全量结论。

## 当前状态

T0080～T0086 已合入。标准部署入口已在最新 dev-global 完整返回成功；完整 P0、四类质量失败、第二真实 OIDC 用户隔离、真实配额、受控日志、诊断反馈和前端主链路已执行。CPU/内存/失败/时长/行数告警已产生并关联真实对象。

T0067 运维手册和 T0068 演示/Beta 交接已合入。RDS 独立恢复、DS 映射读回、恢复后 Keycloak 登录、S3 版本恢复和 CTAS 读回已实测；Polaris 仍为内存元数据，持久化恢复明确未实施。真实 Bedrock 受地区限制，只有规则降级通过。

最终代码候选为 `22715b8ff62e1087bbe9f9fe40675fe735ac1927`。完整命令输出、逻辑 production 环境晋级、DS 镜像回滚结果和临时资源清理状态已登记 T0070；全量无保留发布验收的未通过项也在该报告中明确列出。
