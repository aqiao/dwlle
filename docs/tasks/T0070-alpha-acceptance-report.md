# T0070：Alpha 验收报告与交接

状态：既有 dev-global 的原 P0 剩余实施与验收已完成；全量无保留发布验收未通过
日期：2026-12-02
关联任务：[T0079 Alpha 原 P0 剩余能力集成](T0079-alpha-p0-completion.md)
验收代码候选：`22715b8ff62e1087bbe9f9fe40675fe735ac1927`
验收时间：2026-12-02 11:06 CST（UTC+8）
AWS 环境：既有 `dev-global` / `Dwlle-dev-global-DataPlane`

## 1. 验收口径

本报告覆盖 T0070 原最小闭环之后的全部剩余实施，引用同一最终代码候选上的自动化、真实 API、浏览器和 AWS 证据。文档合入不改变代码行为。不能把既有 dev-global 说成干净账号，不能把逻辑 production Environment 说成独立生产账号，也不能把规则降级说成真实 Bedrock 成功。

详细专项记录：

- [T0066 重复部署与恢复矩阵](T0066-alpha-recovery-report.md)
- [T0067 运维手册](T0067-alpha-operations-runbooks.md)
- [T0068 演示、限制与 Beta 交接](T0068-alpha-demo-beta-handoff.md)
- [T0049 成本基线](T0049-alpha-cost-baseline.md)
- [T0085 告警实现与实时验证](T0085-observability-alerts.md)

## 2. 原 Alpha 第 7 节逐项核对

| # | 验收项 | 结果 | 实际证据与限制 |
|---|---|---|---|
| 1 | 干净 AWS 环境部署发布候选 | **部分通过** | 最新标准 `deploy-data-plane.sh dev-global` 本地完整返回成功，SSM `ab7aecd5-e368-4a16-8821-a5f01f1b8cba` 为 `Success`；同名资源重复应用、无第二套常驻资源，最终 Trino 返回 `"1","page_view","101"`。但使用既有账号/Stack，未做干净账号部署。 |
| 2 | OIDC 登录与 Workspace 权限 | 通过 | 内置浏览器完成真实 Keycloak PKCE 登录并读取真实 API；无效/过期 Token 返回 401，Viewer/Admin 权限和第二用户隔离由 API 自动化覆盖。 |
| 3 | DataSource、测试 Environment 绑定和连接测试 | 通过 | Trino DataSource 真实返回 `succeeded`；不支持引擎返回脱敏失败。浏览器点击连接测试同样成功。SecretRef 只保存引用。 |
| 4 | 内置模板创建 Workflow | 通过 | 浏览器创建 Workflow 11，包含 Trino SQL 与非空质量节点，保持“未发布”，未自动运行；模板 API 和测试覆盖 CTAS 定义。 |
| 5 | 发布、手动运行、CTAS | 通过 | 多张真实 Iceberg CTAS 表生成；not_null Run 4 失败并阻断下游，Schema/预览读取成功。重复部署后既有 CTAS 仍可读取。 |
| 6 | 定时、重试、版本回滚 | 通过 | 最终 P0：回滚目标 v1 生成 v18 和新 DS 映射，历史保留，schedule 最终为 `manual`；原 Run 18、重试 Run 20、attempt 10，复用原 WorkflowVersion。DS schedule offline 使用 PostgreSQL Quartz delegate。 |
| 7 | production Environment 同定义发布 | 通过（逻辑环境） | `verify_environment_promotion.py`：Asset 9 的 development/production Binding ID 为 8/9，SecretRef 分别为 `dwlle/development/trino` 与 `dwlle/production/trino`；相同不可变定义形成 v1 记录 49/50 和不同 DS code，Run 22/23 均成功，production 预览为 `1,page_view,101`。这是 dev-global 内的逻辑环境，不是独立生产账号。 |
| 8 | 查询限制、Dataset Schema/预览 | 通过 | 最终 P0 真实 `query_timeout_seconds=1`、`result_row_limit=1`、`post_query_scan_limit_bytes=1`；配额恢复。浏览器读取行数表 Schema 和 1 行预览成功。 |
| 9 | 质量失败阻断与告警 | 通过 | not_null、unique、row_count、freshness 全部真实失败并阻断下游。unique Run 13、row_count Run 14、freshness Run 15；行数 Alert 24 观测 1、阈值 100，关联 Run 14、QualityResult 6、Dataset 7。 |
| 10 | 失败诊断、候选、证据、建议与反馈 | 通过（规则降级）；真实模型受限 | 浏览器读取真实受控日志、根因候选和证据，保存“有帮助”反馈；不会自动修复。Claude 模型 ACTIVE，但 Converse 返回所在国家/地区不支持 Anthropic，真实 Bedrock 诊断未通过。 |
| 11 | 租户 B 越权拒绝与审计 | 通过 | 最终 P0 使用第二真实 OIDC 用户，tenant-b 为 Admin，tenant-a 的 Workspace/DataAsset/Workflow/Run 全部 403；RBAC 拒绝审计由自动化测试覆盖。 |
| 12 | 恢复矩阵与再次部署 | 通过（Polaris 除外） | 独立 RDS 恢复副本中产品/DS/Keycloak 元数据可读，44 个 DS 映射未匹配数为 0、调度 12；临时 Keycloak 真实登录和 JWKS 验证成功；S3 版本恢复和 CTAS 读回成功。**Polaris 内存元数据持久化恢复未实施。** |
| 13 | 成本、日志、卸载和保留策略 | 部分通过 | 11 月完整成本已刷新，不把区域费用冒充精确分摊；真实日志脱敏、S3 版本/加密/公共访问阻断、RDS 备份/删除保护和重复部署保留已验证。未执行完整 Stack 卸载，故未实测卸载后的保留；当前无 PVC。 |
| 14 | 两分区 synth 与 ARN 检查 | 通过 | 最终代码上 Global/CN synth 均成功，两个输出均无 `arn:aws:` 字面量；不代表中国区已部署。 |

## 3. 最终 P0 API 输出摘要

```json
{
  "status": "succeeded",
  "datasource_connection_tests": {
    "trino_connection": "succeeded",
    "unsupported_connection": "failed",
    "unsupported_result_sanitized": true
  },
  "resource_guardrails": {
    "concurrent_run_status": 429,
    "query_timeout_seconds": 1,
    "result_row_limit": 1,
    "post_query_scan_limit_bytes": 1,
    "quota_restored": true,
    "slow_run_status": "succeeded"
  },
  "tenant_b": {
    "status": "verified",
    "tenant_a_403": ["data_asset", "run", "workflow", "workspace"]
  },
  "workflow_lifecycle": {
    "rollback_version": 18,
    "new_mapping": true,
    "history_preserved": true,
    "schedule": "manual"
  }
}
```

扫描字节是 Trino **执行后统计检查**，不是精确执行前预防。完整机器可读输出为 `final-alpha-p0-result.json`；质量规则为 `alpha-quality-rules-result.json`；环境晋级为 `alpha-environment-promotion-result.json`。

## 4. 告警与前端实证

- 真实 metrics-server 响应 fixture：CPU 0.3804%、内存 28.8776%，低阈值评估生成 Alert；失败和时长告警关联真实 Run。未做持续压力测试。
- Kubernetes `n/u/m` CPU 单位解析和 Pod spec requests/limits 已补回归测试；资源缺失会明确报错。
- 浏览器完成 Dataset Schema/预览、DataSource 连接、Run 质量结果/日志/诊断反馈、配额读取和模板草稿创建。
- 修复 React StrictMode 重复消费 OIDC 授权码和 Vite API 代理配置；并发回调只交换一次 Token。
- 告警只有后端评估/查询，无 Grafana、通知、恢复确认、完整 APM 或 Alerts UI。工作台和部分市场/MCP 页面仍有静态展示数据，不能作为真实指标。

## 5. 恢复与回滚摘要

快照 `dwlle-alpha-acceptance-20261202` 恢复为独立、无公网、加密实例 `dwlle-alpha-recovery-20261202`：

- Workspace 2、WorkflowVersion 44、RoleBinding 2、Run 15、DS workflow 54、调度 12；Scenario 为 0，与源验收 Schema 一致。
- Keycloak Realm/Client/两个用户可读，隔离的恢复 Keycloak 完成 PKCE 登录，Audience `dwlle-api`，JWKS kid 匹配。
- S3 专用探针经过 v1/v2、删除标记和按版本恢复，读回 v1；既有 CTAS 5 个对象有版本，重复部署后查询返回 `"1"`。
- DS 从 `24d34df…` 回滚至 `e0a0333…`，再前进至 `24d34df…`；两次 rollout 和 Trino 数据校验均成功。未据此宣称 RDS Schema 回滚。
- 临时恢复 RDS 和 Keycloak 已删除，源快照保留。Polaris 内存 Catalog 持久化恢复仍未实施。

## 6. 最终自动检查

在代码候选及同内容代码上执行：

```bash
cd infra
npm ci && npm run build && npm run lint && npm test
npx cdk synth -c env=dev-global
npx cdk synth -c env=dev-cn
# 2 suites / 10 tests；两个模板均无 arn:aws: 字面量

cd services/api
uv build && uv run ruff check . && uv run mypy app && uv run pytest
# 166 passed，覆盖率 90%；mypy strict 66 个源码文件通过

cd web
npm run build && npm run typecheck && npm run lint && npm test
# 5 files / 34 passed

scripts/stage-artifacts --verify-only
scripts/stage-images --verify-only
# 标准部署入口已实际调用并通过
```

新增 `verify_environment_promotion.py` 另经 Ruff 和真实双 Environment 执行验证。既有 Starlette TestClient 弃用警告、CDK AMI 可移植性警告及 npm 依赖漏洞未在本任务扩大处理，已交接。

## 7. 清理状态

- 临时恢复 RDS、恢复 Keycloak Deployment/Service 已删除；源快照为 `available`。
- 第二用户测试 Secret 已安排 7 天恢复期删除；短期 Token、metrics Token、登录 Cookie/HTML/Headers 已清理。
- 本地 API、Vite、fixture、浏览器 tab、SSM 本地/远程转发均已停止。
- 所有已合并 worktree 已移除；用户原有 `infra/test/data-plane.test.ts`、`versions.json` 和其他未跟踪文件未混入任务提交。

## 8. 发布结论与 Beta 交接

**既有 dev-global 上的 Alpha 原 P0 剩余功能、真实主链路、运维手册、恢复与回滚证据已经完成。全量无保留发布验收仍未通过，不创建 `v1.0.0-alpha.1` 全量验收 tag。**

剩余阻塞或明确边界：

1. 未在干净 AWS 账号部署，未执行完整 Stack 卸载后的保留验证。
2. Polaris 持久化 Catalog 元数据恢复未实施；不能仅凭 S3 文件存在宣称恢复。
3. 真实 Bedrock 因地区不受支持未通过；规则降级和反馈可用。
4. 告警通知/UI、执行前扫描预防、生产 HA、中国区实测、OpenMetadata、MCP、SeaTunnel 产品化均交接 Beta，不标记为已交付。
