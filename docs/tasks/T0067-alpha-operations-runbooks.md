# T0067：Alpha 部署、升级、回滚与恢复手册

状态：操作手册已建立，实证结果持续以 T0066/T0070 为准
日期：2026-12-02
环境：`dev-global` / `us-east-1`

## 1. 适用边界

本手册覆盖既有 AWS 私网数据平面、FastAPI 验证入口和真实 Workflow。中国区只做 CDK synth，不代表已部署；生产 HA、OpenMetadata、Polaris 产品化和完整灾难恢复不在 Alpha 范围。

所有命令在仓库根目录执行。必须设置 `AWS_PROFILE`，不得把密码、Token 或 SecretString 写入命令历史、代码、文档或日志。EC2 只通过 SSM 管理，不开放 SSH 或公网管理入口。

```bash
export AWS_PROFILE=global_admin
export AWS_REGION=us-east-1
export ENV_NAME=dev-global
```

## 2. 部署前检查

```bash
scripts/stage-artifacts --verify-only
scripts/stage-images --verify-only
cd infra
npm ci
npm run build
npm run lint
npm test
npx cdk synth -c env=dev-global
npx cdk synth -c env=dev-cn
cd ..
```

检查两个 synth 输出不得含字面量 `arn:aws:`。制品只能从 artifacts bucket、CDK Asset、ECR 或 Amazon Linux 官方仓库取得。

## 3. 标准部署与重复部署

```bash
AWS_PROFILE="$AWS_PROFILE" deploy/aws/deploy-data-plane.sh "$ENV_NAME"
```

脚本完成以下操作：校验离线制品、加载并构建镜像、按 digest 推送 ECR、上传部署输入、通过 SSM 应用 Kubernetes manifest，并等待 DS、Trino、Polaris、Keycloak、metrics-server 就绪。最后必须出现：

```text
[dwlle] Verified Trino result: "1","page_view","101"
[dwlle] AWS data plane deployment completed
```

重复执行使用同一入口，不手工创建第二套 Stack、Namespace、RDS 或 Bucket。`polaris-setup` 和 SeaTunnel Job 会先删除同名 Job 再创建，这是任务重跑，不是重复常驻资源。远程 SSM 状态为 `Success` 才可记为成功；本地等待超时不能代替远程状态检查。

## 4. 升级

1. 更新 `versions.json` 中的版本、文件 SHA256 和镜像 digest，并准备对应离线制品。
2. 运行第 2 节全部门禁；涉及 API/Web 时另运行 `uv build && uv run ruff check . && uv run mypy app && uv run pytest` 和 `npm run build && npm run typecheck && npm run lint && npm test`。
3. 创建 RDS 快照后再执行标准部署。DS 使用 `Recreate`，避免单副本新旧 Pod 资源争用。
4. 重新执行真实主链路，而不是只看 Pod Ready：

```bash
export DS_ADMIN_PASSWORD='<从安全凭据输入通道读取>'
USE_RDS=1 VERIFY_CTAS=1 VERIFY_P0=1 \
  deploy/aws/verify-alpha-closure.sh dev-global --republish
```

`DS_ADMIN_PASSWORD` 只应在当前安全会话中提供，不得写入本文件或脚本。第二租户验收还需通过 `VIEWER_TOKEN` 传入另一真实 OIDC 用户的短期 Token。CTAS 和 P0 也可以分别运行：

```bash
cd services/api
uv run python scripts/verify_ctas_quality.py --token "$ACCESS_TOKEN"
uv run python scripts/verify_quality_rules.py --token "$ACCESS_TOKEN"
uv run python scripts/verify_alpha_p0.py --token "$ACCESS_TOKEN" --viewer-token "$VIEWER_TOKEN"
```

## 5. 回滚

### 5.1 Workflow 回滚

Workflow 不修改旧版本，而是从目标历史定义创建新不可变版本和新的 DS 映射：

```bash
curl --fail-with-body -X POST \
  -H "Authorization: Bearer $ACCESS_TOKEN" -H 'Content-Type: application/json' \
  -d '{"target_version":1}' \
  "$API_BASE/api/v1/workflows/$WORKFLOW_ID/rollback"
```

核对新版本号、`external_workflow_code` 和审计；重试必须创建新 Run，不能覆盖失败 Run。停用调度使用 `PUT /workflows/{id}/schedule`，请求 `{ "schedule": "manual" }`。

### 5.2 数据平面镜像回滚

先记录当前 digest 和上一候选 digest。通过 SSM 在私网执行，不在本地直接假设有集群凭据：

```bash
kubectl set image deployment/dolphinscheduler \
  dolphinscheduler="$REPOSITORY_URI@$PREVIOUS_DS_DIGEST" -n dwlle
kubectl rollout status deployment/dolphinscheduler -n dwlle --timeout=10m
kubectl exec deployment/trino -n dwlle -- \
  trino --execute 'SELECT id, event_type, user_id FROM polaris.demo.events'
```

回滚后必须恢复验证。回滚镜像不会回滚 RDS Schema；涉及不兼容数据库变更时必须先停止写入并按第 6 节恢复，不得直接删库。整套基础镜像回滚只有在实际执行并记录输出后才能标记为已演练。

## 6. RDS 备份与独立恢复

禁止用恢复操作覆盖当前实例。以下示例恢复快照到独立、无公网地址的临时实例：

```bash
export SOURCE_DB='<源 RDS 标识>'
export SNAPSHOT_ID='dwlle-alpha-acceptance-20261202'
export RESTORE_DB='dwlle-alpha-recovery-20261202'
aws rds create-db-snapshot \
  --db-instance-identifier "$SOURCE_DB" \
  --db-snapshot-identifier "$SNAPSHOT_ID"
aws rds wait db-snapshot-available --db-snapshot-identifier "$SNAPSHOT_ID"
aws rds restore-db-instance-from-db-snapshot \
  --db-instance-identifier "$RESTORE_DB" \
  --db-snapshot-identifier "$SNAPSHOT_ID" \
  --db-subnet-group-name "$DB_SUBNET_GROUP" \
  --vpc-security-group-ids $SECURITY_GROUP_IDS \
  --no-publicly-accessible
aws rds wait db-instance-available --db-instance-identifier "$RESTORE_DB"
```

通过 bastion 的 `AWS-StartPortForwardingSessionToRemoteHost` 转发恢复实例 5432，再使用 Secrets Manager 中同一恢复代际的凭据执行只读查询。产品 Schema 至少检查：

- `workspaces`、`scenarios`、`workflow_versions`、`role_bindings`、`runs`；
- WorkflowVersion 的 `external_workflow_code` 与 DS workflow code、调度定义一致；
- `keycloak` Schema 中 Realm、`dwlle-web` Client 和用户存在。

恢复后的 Keycloak 必须接入恢复实例并实际完成 OIDC 登录、Discovery 和 JWKS 验证；仅查询表不能替代登录验证。临时实例验证完成后方可删除自己创建的临时资源，保留策略要求的快照不得随实例删除。

## 7. S3 与 CTAS 恢复

确认版本、加密和公共访问配置：

```bash
aws s3api get-bucket-versioning --bucket "$DATA_BUCKET"
aws s3api get-bucket-encryption --bucket "$DATA_BUCKET"
aws s3api get-public-access-block --bucket "$DATA_BUCKET"
```

专用恢复探针依次写入 v1/v2、创建删除标记、确认当前 GET 失败、将 v1 复制回同 Key，再断言读回内容为 v1。不得对真实 CTAS 数据做删除演练。既有 CTAS 对象用 `list-object-versions` 检查版本，并通过 Trino `SELECT` 或 Dataset 预览读回。

当前 Polaris 使用内存元数据。S3 文件仍存在不等于 Catalog 元数据已恢复；Polaris 重启后的 Catalog 持久化恢复未实施，必须交接 Beta。不得仅凭 S3 对象可读就宣称后台 Catalog 恢复成功。

## 8. 告警与指标

InfrastructureBinding 按 Workspace/Environment 保存 CPU、内存、Run 时长和行数阈值。评估与查询：

```bash
curl --fail-with-body -X POST \
  -H "Authorization: Bearer $ACCESS_TOKEN" -H 'Content-Type: application/json' \
  -d '{"workspace_id":1,"environment":"development"}' \
  "$API_BASE/api/v1/alerts/evaluate"
curl --fail-with-body -H "Authorization: Bearer $ACCESS_TOKEN" \
  "$API_BASE/api/v1/alerts?workspace_id=1&environment=development"
```

metrics-server 返回标准 `PodMetricsList`，CPU 可能使用 `n`、`u`、`m` 或无后缀；Pod 资源 requests/limits 从 Pod spec 补充。指标缺失、无资源限制或响应非法时应返回错误，不能伪造 0%。CPU/内存阈值演练使用真实指标；失败和时长告警必须关联真实 Run，行数告警必须关联 QualityResult/Dataset。

## 9. 常见故障

| 现象 | 检查与处理 |
|---|---|
| 本地端口监听但请求超时 | 检查 SSM 会话和远程 `kubectl port-forward` 是否仍存活；监听器存在不代表远端正常，重建通道后重试。 |
| DS schedule 离线报 Quartz BLOB 错误 | 确认使用 `org.quartz.impl.jdbcjobstore.PostgreSQLDelegate`，不要删除产品调度定义来规避。 |
| SQL task 无 channel 或 Trino datasource NPE | 检查 DS 镜像中同版本 Trino processor 和 SQL task shade 制品及 digest。 |
| 告警提示 CPU quantity 非法 | 确认客户端支持 Kubernetes `n/u/m` 单位，并检查 metrics-server 原始 JSON。 |
| 告警提示 resource limits 缺失 | 检查 Pod spec 的 metadata、container name 和 resources requests/limits，以及 data-plane ServiceAccount 的只读 RBAC。 |
| OIDC callback `invalid_code` | 授权码只能交换一次；确认前端共享进行中的 PKCE 交换，React StrictMode 不得重复消费。 |
| Bedrock 返回地区不支持 | 保留规则诊断和反馈，不切换账号或伪造模型结果；记录模型 ID、区域和原始错误类别。 |
| 扫描配额 | 当前是 Trino 执行后统计检查，不能描述为执行前硬阻断。 |

## 10. 验收记录与未实测项

实际部署、Workflow 回滚、DS 镜像回滚/前进、恢复矩阵和输出摘要在 T0066 与 T0070 中逐项登记。本手册中的命令本身不构成通过证据。其他组件的整套基础镜像回滚、干净账号部署、生产 HA、Polaris 持久化恢复和中国区部署不得标记为完成。
