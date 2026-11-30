# T0070：Alpha 最小闭环验收报告与交接

状态：最小闭环已验收；原计划全量 Alpha P0 未验收
日期：2026-11-30
关联任务：[T0069 最小闭环集成与验收](T0069-alpha-end-to-end-acceptance.md)

## 验收口径

用户确认在 2026-12-01 前优先交付最小闭环，复用 dev-global 验证真实主链路，AI 诊断降级为规则错误摘要。本报告只证明实际执行过的项目，不将压缩范围描述为 Alpha 原计划全量 P0 验收通过。

候选提交：`04d8920a3d85b975a7c21bc5bb63ca5e9871d9ef`
验收时间：2026-11-30 10:12 CST（UTC+8）
AWS 环境：`dev-global`，既有 `Dwlle-dev-global-DataPlane`
DS 项目：`dwlle`，项目 code `190831218519264`
实际 DS 镜像 digest：`sha256:e0a0333ba5a6cf9af05928723324dd6c2f4c6088f7a40fe4787dc8b504030056`

## 最小闭环验收记录

| # | 验收项 | 结果 | 验证命令与证据 |
|---|---|---|---|
| 1 | OIDC 登录、Workspace 权限和无效 Token 拒绝 | 通过 | `deploy/aws/verify-alpha-closure.sh dev-global` 使用真实 Keycloak PKCE；API 自动化另覆盖无效 Token 401。内置浏览器实际登录并进入 `Alpha Live Verification`。 |
| 2 | DataSource/Dataset 创建及按 Environment 幂等绑定 | 通过 | `verify_live_closure.py` 创建 Dataset 并 PUT development 绑定；`tests/test_data_assets.py` 覆盖 datasource、三类 Environment、重复 PUT 同一 ID。浏览器显示 Dataset 和开发环境已绑定。 |
| 3 | SecretRef 不保存或输出明文密钥 | 通过（核心范围） | 资产模型仅保存引用；内联 password/token 等字段测试返回 422。验证脚本不硬编码凭据，DS 初始化只在本地私网转发通道执行。未做全量日志安全审计。 |
| 4 | Trino SQL + not_null 质量节点的 DAG 校验和不可变发布 | 通过 | API 自动化覆盖组件参数、输入输出、未知节点和环。真实发布得到 Workflow v1 和不可变版本记录。 |
| 5 | WorkflowVersion 单向编译 DS 并保存映射 | 通过 | 真实返回 `external_workflow_code=191050766802208`；DS 中存在对应工作流，代码没有反向同步路径。 |
| 6 | 手动运行及 DS 状态同步 | 通过 | 真实 Run `1` 为 `succeeded`；浏览器创建 Run `3`，先显示 `queued`，点击同步后显示 `succeeded`。重复执行复用相同外部编码和 Run ID。 |
| 7 | 规则诊断返回摘要、证据和建议，不调用模型、不自动修复 | 通过 | 故意发布缺失表的 SQL Workflow，真实 Run `2` 为 `failed`；返回 `source=rule`、摘要“DS 执行失败：连接或 SQL 错误”、实例失败证据及检查建议。浏览器展示相同内容。 |
| 8 | Trino SELECT 真实执行、超时和结果行数限制 | 通过（实测查询与行数） | 真实查询 `polaris.demo.events` 返回 `[[1,"page_view",101]]`；`max_rows=1` 实测通过。30 秒超时已配置，超时分支由 fake 测试覆盖，未在真实引擎注入超时。 |
| 9 | 前端 Workflow 主链路、运行诊断及 SQL 结果网格 | 通过 | 内置浏览器显示两个真实 Workflow；手动创建 Run、同步状态、查看失败诊断；SQL 页面返回 `1 page_view 101`；数据资产页显示真实 Dataset。 |
| 10 | 两 Tenant 的 Workspace/DataAsset/Workflow/Run 隔离 | 通过（自动化） | `uv run pytest` 覆盖跨 Tenant、同 Tenant 跨 Workspace、Viewer 越权和诊断访问。未在 AWS 中创建第二个真实 OIDC 用户做浏览器隔离演练。 |
| 11 | infra/API/web 完整检查和双分区 synth、ARN 检查 | 通过 | infra 2 suites/10 tests；API 91 tests，覆盖率 91%；web 4 files/23 tests；Global/CN synth 均无 `arn:aws:` 字面量。 |

## 自动检查输出摘要

候选提交及前述源码变更上执行：

```bash
cd infra
npm run build && npm run typecheck && npm run lint && npm test
npx cdk synth -c env=dev-global
npx cdk synth -c env=dev-cn
# 两个模板均检查不到 arn:aws: 字面量

cd services/api
uv build && uv run ruff check . && uv run mypy app && uv run pytest
# 91 passed，覆盖率 91%

cd web
npm run build && npm run typecheck && npm run lint && npm test
# 4 个测试文件，23 passed

scripts/stage-artifacts --verify-only
scripts/stage-images --verify-only
# 全部制品和镜像摘要通过
```

另有 FastAPI TestClient 的 Starlette 弃用警告和既有 CDK AMI 可移植性警告，不影响检查结果；未在本任务扩大处理。

## dev-global 实测记录

真实执行命令：

```bash
DS_ADMIN_PASSWORD='<内部 DS 管理员密码>' AWS_PROFILE=global_admin \
  deploy/aws/verify-alpha-closure.sh dev-global --republish
```

首次完整通过结果：

```json
{
  "workflow_version": 1,
  "external_workflow_code": 191050766802208,
  "run_id": 1,
  "run_status": "succeeded",
  "query_rows": [[1, "page_view", 101]]
}
```

不带 `--republish` 再次执行仍返回同一外部编码和 Run ID，确认重复执行不会创建重复定义。增加失败路径后，验证结果还包含：

```json
{
  "failure_workflow_id": 2,
  "diagnosis_summary": "DS 执行失败：连接或 SQL 错误",
  "diagnosis_source": "rule"
}
```

浏览器实测补充了真实 Keycloak 登录、Run `3` 手动创建和同步、失败诊断展示以及 SQL 结果网格。驻留进程、浏览器 tab 和远程转发均已清理。

## 部署过程中确认并修复的问题

- Apache 二进制包缺少 Trino datasource processor 和 SQL task channel，分别导致创建数据源空指针和 `Cannot find TaskChannel for : SQL`。现已在镜像中加入同版本官方 shade 制品，并纳入 `versions.json`、`.dockerignore` 和回归测试。
- 单副本 DS 滚动更新导致新旧 Pod 同时占用资源，新 Pod Pending。manifest 已改为 `Recreate`，最终 Pod 健康。
- DS 项目分页字段为 `totalList`，Trino datasource 的 database 必须有合法值；验证脚本已适配并使用 `polaris`。
- 验证 SQLite 持久化版本映射，避免重复执行时本地重新生成同名 v1。
- Vite 显式注入私网 OIDC issuer；浏览器驻留模式仅用于验收，默认脚本仍一次性执行并清理。

## 未验收项与 Beta/后续交接

以下项目不在本次最小闭环承诺内，除非后续有实际证据，否则均不得标记为已完成：

- **全量部署验收**：标准 `deploy-data-plane.sh` 在本机 `docker load` 阶段超时后，使用已验证镜像和定向 Kubernetes 更新完成修复；未重新跑完整个标准部署入口。干净 AWS 账号重复部署、恢复矩阵、升级/回滚和保留策略均未验收。
- **原 Alpha P0 功能**：DataSource 真实连接测试、完整监控告警、成本基线、定时与版本回滚、唯一/行数阈值/新鲜度规则、Dataset 预览、内置模板、完整受控日志、完整配额。
- **真实数据链路范围**：本次真实执行 SELECT 和质量检查，未实测 CTAS、扫描量配额、真实引擎超时或真实第二租户浏览器隔离。
- **诊断范围**：本次只有 DS 实例级规则摘要，未获取完整任务日志，未接 Bedrock、模型降级或用户反馈。
- **运维文档**：完整部署、升级、回滚、备份恢复和故障处理手册，完整演示成本说明和 Beta 交接文档。
- **后续阶段范围**：生产 HA、中国区实测、SeaTunnel 产品链路、Polaris 管理界面、OpenMetadata、MCP 和其他 Beta 范围。

对应原任务 T0047～T0049、T0052、T0055～T0058、T0060～T0068 以及完整 T0069 验收均不能据此报告视为完成。

## 发布结论

**压缩后的最小 Alpha 闭环通过验收；原计划全量 Alpha P0 未通过，不能据此创建 `v1.0.0-alpha.1` 验收 tag。**

建议将本候选作为继续迭代的集成分支基线，优先补齐标准部署入口复验、第二租户实测、CTAS 和剩余 P0，而不是将本报告解释为全量 Alpha 发布结论。
