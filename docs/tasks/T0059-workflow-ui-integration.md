# T0059：Alpha 前端最小主链路真实 API 集成

状态：已实现待集成验收
日期：2026-11-27
分支：`feature/T0059-ui-integration`

## 目标与范围

基于 T0069 冻结接口契约，将 Alpha 最小主链路中的模拟执行和固定展示数据替换为真实 `/api/v1` 调用。保留既有 OIDC、主导航及范围外的 Scenario/Solution 原型，不修改后端，不直接访问 DolphinScheduler、Trino 或 OpenMetadata。

## 完成内容

- 在 `web/src/api/client.ts` 集中实现带类型的 DataAsset、DataAssetBinding、Workflow、WorkflowVersion、Run、规则诊断和 Trino Query API；所有请求复用既有 OIDC access token。
- API 客户端支持 JSON 请求、统一错误对象、FastAPI `detail` 错误、HTTP 状态和后端错误文案展示；401 继续触发既有登录失效事件。
- 新增共享 Workspace Context，顶栏选择器使用真实 Workspace 数字 ID 和 `development|test|production` 环境；主链路页面随选择重新加载，不再回退到演示 Workspace。通过请求序号避免慢响应覆盖新 Workspace 数据。
- 数据资产与数据源页面支持 Workspace 级数据源/数据集列表、搜索、创建、空态、加载与错误状态；支持按当前 Environment 幂等保存和查看 Binding，数据集维护 Catalog/库表，数据源维护 host/port，凭据仅输入 SecretRef。
- 工作流页面支持列表、创建、进入编辑器、发布和手动运行。编辑器采用可靠的表单形式，固定编排 `trino_sql(sql-1) → quality_check(quality-1)`，质量规则为 `not_null`，可读取最近发布版本并作为新版本的编辑起点。
- 发布仅提交冻结的 WorkflowDefinition；手动运行仅展示后端创建的 Run ID 和返回状态，不推断引擎执行成功。外部工作流编码只作为文本展示，不提供引擎链接。
- 运行中心支持 Workspace 级 Run 列表、详情读取、手动同步、后端错误摘要和规则诊断的摘要/分类/证据/建议展示；移除固定节点状态、日志、指标和 AI 诊断内容。
- SQL 工作台支持单条 SELECT/WITH 请求、1～1000 行限制参数、查询历史、真实动态结果网格、0 行结果、`status=failed` 和 HTTP 错误展示；移除固定结果行与模拟成功提示。
- 移除运行导航中的固定失败数量。OIDC、Scenario/Solution、方案市场和开发者集成等范围外页面保持既有原型行为。

## 验收标准核对

- [x] 所有主链路请求集中在类型化 API 客户端并复用 OIDC token —— `web/src/api/client.test.ts` 验证 Authorization、Workspace 查询参数和 JSON Binding 请求；全仓 `fetch` 检查确认领域请求未散落在页面中。
- [x] DataAsset 数据源/数据集列表、创建和环境绑定 —— `web/src/pages/MainPath.test.tsx` 分别覆盖数据集生产绑定和数据源开发绑定，断言实际 URL、Workspace ID、Environment 和请求体。
- [x] Workflow 列表/创建、简单定义编辑、发布和手动运行 —— 同文件断言两个节点类型、配置、边、发布版本和 `queued` 运行状态；另有 Workspace 切换测试。
- [x] Run 列表/详情、状态同步和规则诊断 —— 同文件验证同步状态及规则来源的证据、建议、分类，不包含虚构节点日志或指标。
- [x] SQL SELECT 执行和真实结果网格 —— 同文件验证查询请求体、动态列与行；覆盖 HTTP 400 和响应 `status=failed`，不生成成功结果。
- [x] 明确的加载、错误和空状态 —— 各页面实现对应状态；测试覆盖初始空列表、后端校验错误、查询错误及 Workspace 加载失败。
- [x] 不使用 DS/OpenMetadata 链接、iframe、特权 API 或伪造执行成功 —— 主链路仅调用 `web/src/api/client.ts` 中 `/api/v1` 公共接口；手动运行测试明确断言不显示 `succeeded`。
- [x] 保留 OIDC 和范围外原型导航 —— `web/src/App.test.tsx` 覆盖 OIDC 登录/登出、Workspace 选择器、Solution 安装原型及 Scenario/市场/集成导航。
- [x] 前端工程质量门禁 —— 在 `web/` 执行 `npm ci && npm run build && npm run typecheck && npm run lint && npm test`，全部通过；Vitest 共 4 个测试文件、23 项测试通过，Vite 生产构建成功。

验证输出摘要：

```text
vite v8.3.5 building client environment for production...
✓ 43 modules transformed.
✓ built in 597ms

Test Files  4 passed (4)
Tests       23 passed (23)
```

## 偏离任务说明之处

- 按任务允许范围，以两个节点的表单编辑器替代复杂 DAG 画布；只支持冻结契约规定的 `trino_sql → quality_check` 和 `not_null`。
- 当前契约没有独立草稿保存接口，因此编辑器将当前表单直接发布为新的不可变 WorkflowVersion，不虚构草稿保存成功。
- 未进行真实后端、浏览器端到端、AWS、DS 或 Trino 实测。本分支基线 `d9bf7f4` 尚不包含并行后端分支的新接口，按并行边界仅使用 mock fetch 验证请求契约和页面行为；真实主链路需在集成分支串行验收。

## 集成注意事项

- 手动运行保持 `POST /workflows/{workflow_id}/runs`，请求体为空 JSON 对象；Environment 由工作流及后端发布/绑定上下文决定，前端未自行增加契约外参数。
- 数据集 Binding 保存 `catalog/database_name/table_name`，数据源 Binding 保存 `connection_config.host/port`；其他字段以空字符串或空对象提交，不包含密码字段。
- 查询历史只依赖冻结的 QueryResult 字段，不要求后端额外返回 SQL 文本或执行 Profile。
- 范围外页面仍是原型，其中的演示文案和模拟安装行为不得作为 Alpha 主链路验收证据。
