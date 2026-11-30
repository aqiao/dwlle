# T0085：Alpha 可观测性阈值告警后端

状态：已实现待验收
日期：2026-11-30
基线：`4208703`

## 目标与边界

实现 Alpha 后端阈值告警：Workspace/Environment 的 InfrastructureBinding、CPU/内存指标、失败 Run、长运行时长及表行数阈值。指标提供方可注入，标准库 HTTP 实现仅通过环境变量配置。

本任务不实现 Grafana、通知渠道、告警确认/恢复、完整 APM 或分布式追踪，不修改 Workflow 生命周期、质量、DataSource、诊断、Web 或 AWS 部署。

## 实现内容

- `InfrastructureBinding` 以 `(workspace_id, environment)` 唯一，保存 Kubernetes namespace、CPU/内存百分比、Run 时长秒数及最小表行数阈值。
- Admin 可通过 `PUT /api/v1/workspaces/{workspace_id}/infrastructure-bindings/{environment}` 创建或更新绑定；Viewer 及以上可用同路径 GET。更新和越权拒绝保留审计。
- `Alert` 保存 Tenant、Workspace、Environment、类型、观测值、阈值及可选 Run、QualityResult、DatasetAsset 关联。稳定去重键和数据库唯一约束保证重复评估不产生重复 Alert，重复评估会刷新观测值和阈值。
- `AlertService` 通过窄 `KubernetesMetricsProvider` 获取 Environment 的 CPU/内存百分比；按 Workflow Environment 评估失败 Run 和超过时长的运行中/已结束 Run；从 dwlle 权威 `QualityResult` 读取行数观测值。
- 行数规则只在 `QualityResult.rule=row_count` 且 `observed_value` 为非负整数字符串时比较 InfrastructureBinding 阈值。没有数值观测时不推测行数、不生成行数告警；Run 本身失败时仍可产生失败告警。
- `GET /api/v1/alerts?workspace_id=1&environment=development` 要求 Viewer；`POST /api/v1/alerts/evaluate` 要求 Developer，请求体为 `{"workspace_id":1,"environment":"development"}`，Environment 省略时使用 Workspace 当前 Environment。评估成功写 `alert.evaluate` 审计，RBAC 拒绝沿用已有 `workspace.access` 拒绝审计。
- `HTTPKubernetesMetricsProvider` 使用 `urllib.request`，读取 `{ "cpu_percent": 0, "memory_percent": 0 }`。配置为空、URL 不合法、请求失败或响应不合法时返回明确错误，不伪造指标。

## 配置

| 环境变量 | 默认值 | 说明 |
|---|---|---|
| `DWLLE_KUBERNETES_METRICS_URL` | 空 | HTTP(S) URL 模板，使用 `{namespace}` 作为 URL 编码后的 namespace 占位符 |
| `DWLLE_KUBERNETES_METRICS_TOKEN` | 空 | 可选 Bearer Token，由密钥管理注入；禁止 URL 内嵌凭据 |
| `DWLLE_KUBERNETES_METRICS_TIMEOUT_SECONDS` | `5` | 请求超时，允许 1～60 秒 |

示例：`http://metrics-api:8080/api/v1/environment?namespace={namespace}`。该 HTTP JSON 契约是 Alpha 的窄适配接口，不代表已部署 Prometheus、Grafana 或 Kubernetes metrics-server。

## 验收标准核对

- [x] Workspace/Environment InfrastructureBinding 与四类阈值 —— SQLAlchemy 唯一约束、Pydantic 校验及绑定 GET/PUT 测试。
- [x] CPU/内存、失败、运行时长、行数故障注入 —— `uv run pytest tests/test_observability_alerts.py --no-cov`，8 项通过；失败/时长/行数均断言 Run ID 关联。
- [x] Workspace 告警查询和评估、RBAC、幂等 —— API 测试重复评估 ID 不变且 Alert 总数不增加，Viewer 可读取、Developer 可评估、Admin 才可修改绑定。
- [x] 租户隔离与审计 —— 跨 Tenant 查询/评估返回 403，Tenant B 列表不含 Tenant A Alert；成功和拒绝事件均有断言。
- [x] 可注入指标提供方及环境配置的标准库 HTTP 实现 —— fake provider 覆盖故障注入；HTTP 测试断言 URL 编码、Token 请求头和超时。
- [x] Python 静态检查 —— `uv run ruff check app tests/test_observability_alerts.py`、`uv run mypy app` 通过。

## 尚未完成的实时验证

- 未操作 AWS，未在真实 dev-global/EKS 部署本分支，未验证真实 OIDC 用户从绑定到评估的完整链路。
- 未部署或验证真实 Kubernetes 指标 HTTP 适配端点，未注入真实 CPU/内存压力；当前证据均为可注入 fake 和标准库客户端单元/API 测试。
- 当前 DolphinScheduler 质量结果适配路径不保证提供数值型 `observed_value`。本实现只在 dwlle QualityResult 已有精确行数时告警；真实 Trino/DS 行数结果到 QualityResult 再到 Alert 的端到端链路仍需联调，不能据本任务宣称已通过。
- 未执行真实长任务和失败工作流的 DS 状态同步后告警验证；测试直接使用持久化 Run 故障状态。
- 未实现也未验证 Grafana、通知、告警恢复、完整 APM/追踪。

## 交付检查

- `uv run ruff check .`：通过。
- `uv run mypy app`：通过，65 个源码文件无问题（配置 `strict = true`）。
- `uv run pytest`：162 项通过，总覆盖率 91%；仅有既存 Starlette TestClient 弃用警告。
- `git diff --check`：通过。

上述结果来自本地 SQLite、fake provider 和 HTTP 客户端测试，不替代前述实时验收。
