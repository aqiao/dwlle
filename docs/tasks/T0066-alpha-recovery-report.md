# T0066：Alpha 重复部署与恢复矩阵

状态：恢复矩阵已实测；Polaris 持久化恢复未实施
日期：2026-12-02
环境：`dev-global` / `us-east-1`

## 1. 重复部署

执行：

```bash
AWS_PROFILE=global_admin deploy/aws/deploy-data-plane.sh dev-global
```

本地脚本完整返回成功，远程 SSM 命令 `ab7aecd5-e368-4a16-8821-a5f01f1b8cba` 为 `Success`。DS、Trino、Polaris、Keycloak、metrics-server rollout 均成功，同名 Kubernetes 资源显示 `unchanged` 或 `configured`，没有创建第二套常驻资源。SeaTunnel 和 Polaris setup 使用同名 Job 重跑。最终输出：

```text
[dwlle] Verified Trino result: "1","page_view","101"
[dwlle] AWS data plane deployment completed
```

RDS 保持加密、单 AZ、7 天自动备份、删除保护、无公网地址；S3 保持版本化、AES256 和全部公共访问阻断。重复部署没有删除 RDS 或数据桶。

## 2. 恢复矩阵

| 对象 | 结果 | 实际动作与可观察结果 |
|---|---|---|
| 产品 RDS 元数据 | 通过 | 创建 `dwlle-alpha-acceptance-20261202` 快照并恢复为独立、无公网、加密实例 `dwlle-alpha-recovery-20261202`。只读查询得到 Workspace 2、WorkflowVersion 44、RoleBinding 2、Run 15；Scenario 为 0，与源验收 Schema 一致，不虚构 Scenario 数据。 |
| DS 元数据 | 通过 | 恢复实例中 DS workflow 54、调度 12；44 个非空 `external_workflow_code` 与 DS workflow 定义逐一匹配，未匹配数为 0，12 个调度映射可读。 |
| Keycloak 元数据 | 通过 | 恢复副本中 Realm 1、`dwlle-web` Client 1、alpha-admin/alpha-viewer 用户 2。启动隔离的临时 `keycloak-recovery` 连接恢复 RDS，真实 PKCE 登录成功，issuer 为恢复通道，audience 为 `dwlle-api`，Token kid 与恢复 Realm JWKS 匹配。 |
| 后台 Catalog/Polaris 元数据 | **未实施** | 当前 Polaris 使用内存元数据。未实施持久化 Catalog 备份/恢复，不将 S3 文件存在描述为 Polaris 恢复成功，交接 Beta。 |
| S3 CTAS 数据 | 通过（限定范围） | 专用探针写入 v1/v2、创建删除标记、确认 GET 失败后按版本恢复 v1，读回内容正确。既有 row_count CTAS 表 5 个对象均有版本且无删除标记；重复部署后 Trino `SELECT id` 返回 `"1"`。未删除或改写真实 CTAS 数据。 |
| 相关持久卷 | 不适用 | 当前 DS、Trino、Polaris、Keycloak 未使用 PVC 持久卷；产品元数据在 RDS，CTAS 数据在 S3，不虚构 EBS/PVC 快照演练。 |

恢复验证不覆盖现有 RDS，临时 Keycloak 使用独立 Deployment/Service。RDS 读回使用 Secrets Manager 中同一代际凭据和私网转发，没有输出密钥。

## 3. 基础镜像回滚

通过私网 SSM 将 DS 从 `sha256:24d34df25dd8650de079d3fb4dd03ad303daa096fb8b67409e05d924f6363ee7` 回滚到 `sha256:e0a0333ba5a6cf9af05928723324dd6c2f4c6088f7a40fe4787dc8b504030056`，rollout 成功后 Trino 返回 `"1","page_view","101"`；随后前进到原 digest，rollout 再次成功并返回相同数据。实际输出保存在验收记录 `alpha-ds-image-rollback.json`。该演练只回滚 DS 镜像，不声称已回滚 RDS Schema。

## 4. 保留与清理

源快照保留。临时恢复实例、临时 Keycloak 和转发进程在验证后清理；最终清理状态在 T0070 记录。S3 恢复探针很小且版本化保留，不影响真实 CTAS 前缀。

## 5. 结论与限制

标准重复部署、产品 RDS/DS/Keycloak 恢复和 S3 限定范围恢复已实测。Polaris 持久化恢复未实施，干净 AWS 账号、生产 HA、跨 Region 容灾和中国区实际部署仍不在本证据范围。任何未登记的回滚步骤不得仅凭运维手册视为已演练。
