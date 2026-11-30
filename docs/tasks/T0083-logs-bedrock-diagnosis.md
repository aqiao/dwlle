# T0083：受控日志、Bedrock 只读诊断与反馈

状态：已实现待集成验收
日期：2026-11-30
基线：`4643ac1`
关联任务：[T0079 Alpha 原 P0 剩余能力集成](T0079-alpha-p0-completion.md)

## 目标与范围

交付 Alpha P0 的受控 DS 任务日志、失败上下文收集、Amazon Bedrock 只读诊断、确定性规则降级和用户反馈。仅修改 API、对应测试、版本记录和文档；不修改 Workflow 生命周期、质量、DataSource 配额或 Web，不执行 AWS/Bedrock 真实调用。

## 完成内容

### 受控日志

- 在集中式 `DolphinSchedulerClient` 增加任务实例和日志查询，使用 DS 3.4.3 的 `task-instances` 与 `log/detail` 接口，认证、超时和错误处理复用现有 client。
- 新增 `GET /api/v1/runs/{run_id}/logs?limit=100`，要求 Viewer 及以上 Workspace 角色，并通过 Run 的 Tenant/Workspace 关系授权。
- 每次最多返回 100 条任务日志，每条 message 最多 4000 字符；任务名、状态和日志均经过脱敏，响应不包含 DS 地址或 Token。
- 日志仍保存在数据平面，控制平面只提供受权限保护的实时查询入口，不向浏览器开放 DS 直连路径。

### 诊断上下文与模型

- 收集当前失败 Run、最多 20 条日志、同 Tenant/Workspace/Workflow 的最近 5 条运行元数据、实际执行的 WorkflowVersion，以及与前一版本相比的节点和边变更。
- 对密码、Token、Bearer/Basic Authorization、URL 凭据、AWS 密钥、私钥和敏感字段递归脱敏后再构造模型上下文；日志和上下文长度均有上限。
- 新增 `ModelProvider` 抽象和 Amazon Bedrock Converse 实现，模型 ID 默认为 `anthropic.claude-sonnet-5-5`，不使用浮动别名，不配置长期密钥。
- 模型没有工具、数据库或执行引擎访问能力，只返回摘要、最多三个根因候选、证据引用和人工建议。
- 服务端校验每个候选的证据引用必须来自已收集证据；模型不可用、响应格式错误或引用未知证据时，返回原有规则摘要和建议，`source=rule`、`model_provider=null`。
- 未增加自动修改 Workflow、重启、扩容或 SQL 修复能力。

### API 兼容与反馈

`GET /api/v1/runs/{run_id}/diagnosis` 保留原有 `summary`、`category`、`evidence`、`suggestions` 和 `source` 字段，新增：

- `root_cause_candidates`：最多三个 `{cause, evidence_references}`；
- `model_provider`：模型成功时为提供方名称，规则降级时为空；
- `evidence_references`：响应证据对应的稳定引用；
- `feedback`：当前用户自己的反馈，未提交时为空。

新增 `PUT /api/v1/runs/{run_id}/diagnosis/feedback`，请求为 `{ "helpful": true }`。Viewer 可创建或修改自己的反馈；`diagnosis_feedback` 表以 `run_id + user_id` 唯一，并在查询中同时限定 Tenant、Run 和 User，其他用户及其他 Tenant 不能读取或修改该反馈。反馈写操作记录审计。

### 环境配置

| 环境变量 | 默认值 | 用途 |
|---|---|---|
| `DWLLE_MODEL_PROVIDER` | `rule` | `rule` 仅规则；`bedrock` 启用 Bedrock |
| `DWLLE_BEDROCK_REGION` | 空 | Bedrock Runtime Global Region |
| `DWLLE_BEDROCK_MODEL_ID` | `anthropic.claude-sonnet-5-5` | 目标模型 ID |
| `DWLLE_BEDROCK_TIMEOUT_SECONDS` | `15` | 连接和读取超时 |

新增 Python 依赖 `boto3>=1.35,<2` 并更新 `uv.lock`。托管模型已登记到 `versions.json` 的 `models` 清单，不需要制品 sha256。

## 验收标准核对

- [x] Viewer 可读取受控、有限且脱敏的任务日志，浏览器不直接访问 DS —— `tests/test_run_logs.py`、`tests/test_dolphinscheduler_client.py` 覆盖角色、跨 Tenant 拒绝、条数/字符上限、脱敏和 DS 请求契约。
- [x] 收集日志、最近运行、WorkflowVersion 和最近变更，发送模型前脱敏 —— `tests/test_diagnosis.py` 检查 fake provider 收到的完整结构化上下文，并验证密码不会进入上下文。
- [x] Bedrock 使用固定模型、只读输出、最多三个候选和证据建议 —— fake Converse 请求检查模型 ID、无 tools；Pydantic 与服务端共同限制候选数和证据来源。
- [x] 模型不可用时保留规则摘要 —— fake provider 抛出 unavailable 或返回未知证据时均验证原规则响应。
- [x] 有帮助/无帮助反馈持久化、可按当前用户查询且 Tenant 隔离 —— API 测试覆盖 Viewer 提交、更新、他人不可见、跨 Tenant 拒绝和唯一记录。
- [x] API 向后兼容 —— 原诊断字段和规则默认值保留，仅增加可选响应字段；既有运行测试继续通过。
- [x] 不自动修复、重启、扩容或修复 SQL —— 模型请求无工具，代码只调用模型推理和反馈持久化，没有执行写工具。
- [ ] 真实 DS/Bedrock/AWS 集成验收 —— 按任务边界未执行；全部外部响应均使用 fake，不宣称真实 Bedrock 成功。

## 验证命令与结果

在 `services/api/` 执行：

```bash
uv run ruff check .
# All checks passed!

uv run mypy app
# Success: no issues found in 51 source files

uv run pytest
# 103 passed, 1 warning；总覆盖率 91%
```

警告来自现有 FastAPI TestClient/httpx 的弃用提示，与本次功能无关。

## 集成注意事项

1. DS 接口路径、参数和响应结构目前由 fake 契约测试验证；主会话需在真实 DS 3.4.3 验证任务分页、日志响应和管理服务账号权限。当前受控读取只取第一页任务及每个任务首段日志，不是完整日志导出。
2. Bedrock 未真实调用。部署时需配置上述环境变量、模型访问和 EKS workload identity 的最小 `InvokeModel` 权限，并在 Global Region 做独立验收；不声明中国区可用。
3. 反馈表通过现有 `init_db()`/`Base.metadata.create_all` 创建。后续若引入正式迁移工具，需要把 `diagnosis_feedback` 纳入迁移。
4. Web 未修改。前端集成只能调用上述 dwlle API，不应新增 DS 地址、Token、iframe 或深链接。
5. 诊断日志获取失败不会阻断规则摘要；直接日志 API 仍会如实返回 DS 配置、连接或权限错误，不伪造日志成功。

## 偏离任务说明之处

无。未进行 merge、push、deploy 或 AWS 访问。
