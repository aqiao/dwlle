# T0049：Alpha 最小资源与成本基线

状态：已记录基线，待持续复核
日期：2026-11-30
环境：`dev-global` / `us-east-1`

## 实测资源

| 资源 | 当前规格与数量 | 备注 |
|---|---|---|
| EKS | 1 个私有集群，Kubernetes 1.36 | 仅私网端点 |
| EKS 节点 | `t4g.medium`，desired 2、min 1、max 3 | AL2023 ARM64 |
| Bastion | `t4g.micro` × 1 | 无公网 IP，SSM 管理 |
| RDS PostgreSQL | `db.t4g.micro` × 1，16.15，100 GiB | 单可用区、加密、7 天自动备份、删除保护 |
| 常驻数据平面 | DS、Trino、Polaris、Keycloak、metrics-server 各 1 副本 | DS/Trino 请求各 500m CPU、1536Mi 内存 |
| 对象存储 | artifacts bucket、data bucket 各 1 | 版本化、加密、阻止公共访问、RETAIN |
| ECR | 1 个仓库，生命周期最多 20 个镜像 | 不可变 digest 部署 |
| 网络 | 2 AZ、1 个 NAT Gateway | 无公网管理入口 |

## 可获得的实际账单

通过以下命令查询 2026-11-01～2026-11-30（`End=2026-12-01`，Cost Explorer 返回 `Estimated=true`）：

```bash
AWS_PROFILE=global_admin AWS_REGION=us-east-1 \
  aws ce get-cost-and-usage \
  --time-period Start=2026-11-01,End=2026-12-01 \
  --granularity MONTHLY --metrics UnblendedCost \
  --filter '{"Dimensions":{"Key":"REGION","Values":["us-east-1"]}}' \
  --group-by Type=DIMENSION,Key=SERVICE
```

区域内与 dwlle 相关的服务金额（USD，不能直接视为 dwlle 独占成本）：

| 服务 | 区域内金额 | 归属限制 |
|---|---:|---|
| EKS | 26.0434280084 | 可能含其他集群，需资源级账单进一步拆分 |
| RDS | 1.2161204618 | 可能含其他 RDS 实例 |
| EC2 Compute | 25.8108909242 | 含非 dwlle 实例，不能全归入 Alpha |
| EC2 - Other | 29.2345355339 | 含存储、网络等其他账号资源 |
| VPC | 2.0207376215 | 含其他 VPC/NAT 资源 |
| ECR | 0.0181446475 | 与镜像存储相关，但不是 dwlle 独占证明 |
| S3 | 0.1909400183 | 含其他桶 |
| CloudWatch | 0.0086447160 | 含其他日志和指标 |
| Secrets Manager | 0.0001540800 | 含其他 Secret |
| CloudFormation | 0.0535301800 | 含其他 Stack |

`Project=dwlle` 标签查询返回 0，说明当前成本分配标签未启用或账单尚未按该标签归集，不能用标签金额冒充真实成本。

## 估算方式

- 常驻成本按 `实例小时单价 × 实际运行小时` 估算；EKS、EC2、RDS、NAT 分项列出，不把整个账号总额归给 dwlle。
- S3/ECR 按实际存储量和请求量；SeaTunnel/Trino 按任务运行时的数据扫描和 S3 请求变化观察。
- Bedrock 在接入前查询模型开通与区域价格，记录输入/输出 Token，不用固定月费估算。
- 后续每周记录 desired 节点数、实际运行小时、RDS 规格、S3 存储和账单差异；未获得资源级账单的金额只标“可能相关”，不标“dwlle 精确成本”。

## 结论与限制

当前可确认最小常驻拓扑和可获得的相关服务金额，但无法从现有 Cost Explorer 数据精确分摊 dwlle 独占成本。不得将区域内 EC2、EKS 或账号全部费用直接写成 Alpha 成本，也不虚构 Workflow 级精确账单分摊。
