# T0068：Alpha 演示、已知限制与 Beta 交接

状态：演示与交接清单已建立，最终候选证据以 T0070 为准
日期：2026-12-02

## 1. 演示原则

演示使用真实 `dev-global`、Keycloak、RDS、DS、Trino 和 S3，不开放公网管理入口。不得把工作台展示卡片、静态市场模板或 mock MCP/服务账号数据描述为真实运行数据。真正的验收值必须来自 API、执行引擎或 AWS 输出。

演示前执行：

```bash
export AWS_PROFILE=global_admin AWS_REGION=us-east-1
scripts/stage-artifacts --verify-only
scripts/stage-images --verify-only
deploy/aws/deploy-data-plane.sh dev-global
```

标准入口返回成功后，再启动验证环境。`USE_RDS=1 KEEP_ALIVE=1` 会保留前端供人工演示；结束时停止脚本，清理本地/远程转发和短期 Token 文件。

```bash
export DS_ADMIN_PASSWORD='<从安全凭据输入通道读取>'
USE_RDS=1 KEEP_ALIVE=1 VERIFY_CTAS=1 VERIFY_P0=1 \
  deploy/aws/verify-alpha-closure.sh dev-global --republish
```

打开 `http://127.0.0.1:5173`，通过 OIDC Authorization Code + PKCE 登录。演示使用开发环境和 `Alpha Live Verification` Workspace。不要把密码或 Token 放入截图、URL、文档和录制内容。

## 2. 可重复主链路

### 2.1 资产和连接

1. 在数据资产页选择 `Alpha P0 Trino DataSource`，点击“测试连接”，应显示 `succeeded / Trino connection succeeded`。
2. 选择真实 Dataset，确认 development 绑定，再读取 Schema 和限量预览。
3. 说明 SecretRef 只保存引用，浏览器不直接接触 Secrets Manager 或 DS。

### 2.2 模板、发布和 CTAS

1. 在“工作流模板”选择内置 `trino-ctas-quality`，填写唯一 Workflow 标识、输出 Dataset、源表、目标表和非空字段。
2. 创建后必须进入草稿编辑器，显示两个节点且“未发布”；模板不会自动发布或运行。
3. 发布不可变版本并手动运行。自动化 CTAS 验证使用唯一表名，避免覆盖既有表：

```bash
cd services/api
uv run python scripts/verify_ctas_quality.py --token "$ACCESS_TOKEN"
```

预期：新 Iceberg 表生成，not_null 失败让 Run 为 `failed`，下游不执行，Schema/预览可读且 QualityResult 持久化。

### 2.3 完整质量规则

```bash
uv run python scripts/verify_quality_rules.py --token "$ACCESS_TOKEN"
```

脚本分别创建 duplicate、单行和旧时间戳 CTAS 表。unique、row_count、freshness 必须全部真实失败；行数告警应返回实际 `observed_value=1.0`，并关联 Run、QualityResult 和 Dataset。此前 not_null 验证与这三项合并覆盖四类规则。

### 2.4 调度、回滚、重试、日志和诊断

```bash
uv run python scripts/verify_alpha_p0.py \
  --token "$ACCESS_TOKEN" --viewer-token "$VIEWER_TOKEN"
```

演示或核对：调度启停、重试生成新 Run 且 attempt 递增、回滚生成新不可变版本、受控日志脱敏、规则诊断的证据引用和建议、反馈保存。诊断不会自动改 Workflow、重启服务、扩容或执行修复 SQL。

### 2.5 配额、第二租户和告警

P0 脚本分别验证真实查询超时、最大返回行数、执行后扫描量检查、并发 429 和配额恢复。扫描量是执行后检查，不是精确事前阻断。

第二真实 OIDC 用户属于 tenant-b，访问 tenant-a 的 Workspace、DataAsset、Workflow、Run 均应为 403。告警评估使用：

```bash
curl --fail-with-body -X POST \
  -H "Authorization: Bearer $ACCESS_TOKEN" -H 'Content-Type: application/json' \
  -d '{"workspace_id":1,"environment":"development"}' \
  "$API_BASE/api/v1/alerts/evaluate"
```

CPU/内存来自 Kubernetes 指标；失败/时长关联 Run；行数关联 QualityResult。当前未交付 Grafana、通知渠道、告警确认/恢复或专门 Alerts UI，不能口头补充这些能力。

## 3. 本次浏览器实测路径

2026-12-02 在内置浏览器完成：真实 Keycloak 登录、Dataset Schema 和 1 行预览、Trino 连接测试、Run 14 质量结果和受控日志、规则诊断及“有帮助”反馈、Workspace 配额读取，以及 Workflow 11 内置模板草稿创建。草稿未自动发布或运行。

React StrictMode 重复消费授权码的问题已通过共享进行中的 PKCE 交换修复；Vite 开发代理必须指向真实 API 端口。前端自动化为 5 个文件、34 项测试。

## 4. 成本说明

成本基线见 [T0049](T0049-alpha-cost-baseline.md)。最小拓扑为私有 EKS、2 个 ARM64 节点、1 个私网 bastion、单 AZ 加密 RDS、DS/Trino/Polaris/Keycloak/metrics-server 各一副本、S3 和 ECR。

2026 年 11 月区域内可能相关费用包括 EKS 26.0434、EC2 Compute 25.8109、EC2-Other 29.2345、RDS 1.2161、VPC 2.0207 USD。它们不是 dwlle 独占精确账单；不得将账号内 DMS、MSK、OpenSearch、Kinesis Analytics 等费用归入 Alpha。Workflow 级精确成本分摊未实现。

## 5. 已知限制

- **Bedrock**：`anthropic.claude-sonnet-5-5` 查询为 ACTIVE，但真实 Converse 返回所在国家/地区不支持 Anthropic 模型。规则降级和反馈已验证，真实模型诊断未通过。
- **Polaris**：Alpha 是内存 Catalog 元数据。S3 数据版本恢复不等于 Catalog 恢复，持久化恢复未实施。
- **扫描配额**：依赖 Trino 执行后统计，不是执行前硬限制。
- **告警**：有后端阈值评估和查询，没有 Grafana、通知平台、完整 APM、追踪和 Alerts UI。
- **部署**：只实跑既有 dev-global；dev-cn 仅 synth。干净账号、生产 HA、跨 Region 容灾未验收。
- **展示数据**：工作台趋势/成本、部分市场卡片、MCP/服务账号页面含静态展示内容，不属于真实 P0 证据。
- **恢复**：以 T0066 实际矩阵为准；未执行的步骤不能因手册存在而视为完成。
- **依赖检查**：`npm ci` 仍报告依赖漏洞，未在本任务进行可能引入不兼容升级的范围外处理，交接时需单独评估。

## 6. Beta 交接优先级

| 优先级 | 交接项 | 接续要求 |
|---|---|---|
| P0 | Polaris 持久化元数据与恢复 | 选定持久化后端，验证重启/恢复后既有 CTAS 表可读，不以 S3 文件存在代替。 |
| P0 | 可用区域的 Bedrock 实证 | 在组织允许的区域和账号完成模型访问审批、Converse、证据引用、Token 成本和脱敏复验。 |
| P0 | 告警触达与展示 | 增加通知、恢复/确认和真实 Alerts UI；保持 Workspace 隔离与 Run/QualityResult 关联。 |
| P0 | 完整恢复与回滚 | 补干净账号、整套镜像回滚、恢复后 OIDC 登录和保留策略演练；记录 RPO/RTO。 |
| P1 | 执行前资源预防 | 评估 Trino 资源组和会话能力；未实现前继续明确执行后检查。 |
| P1 | OpenMetadata | 按 Beta ADR 实现部署、血缘初始化/查询、人工修正、SSO 和恢复，不回建 dwlle 第二血缘权威。 |
| P1 | SeaTunnel 产品链路 | 将已有后台批任务扩展到受控产品 Workflow，不宣称 Alpha 已交付批量接入产品化。 |
| P1 | MCP | 按 Beta 范围实现统一 OIDC/RBAC/审计和真实工具，静态页面不能作为完成证据。 |
| P1 | 中国区实测与生产 HA | 在目标分区实际部署，验证制品、域名后缀、服务可用区、HA、备份和故障转移。 |
| P2 | 成本与依赖治理 | 启用成本分配标签、资源级账单和 Workflow 成本观测；单独评估 npm 漏洞修复升级。 |

## 7. 交接门禁

交接时提供最终候选 SHA、T0066 恢复矩阵、T0067 运维手册、T0070 验收报告和实际命令输出。任何“未实测”“外部服务限制”“静态展示”都必须保留，不得为了提高完成率改写为通过。
