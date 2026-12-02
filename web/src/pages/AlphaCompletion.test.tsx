import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import App from '../App'
import type {
  DataAsset,
  DataAssetBinding,
  QualityRule,
  Run,
  Workflow,
  WorkflowDefinition,
  WorkflowVersion,
  Workspace,
} from '../api/client'
import { jsonResponse, mockCurrentUser } from '../test/setup'

const workspace: Workspace = {
  id: 1,
  tenant_id: 'tenant-a',
  workspace_key: 'retail',
  name: '零售经营分析',
  description: '',
  environment: 'production',
  created_at: '2026-11-01T00:00:00',
  updated_at: '2026-11-01T00:00:00',
}

const dataset: DataAsset = {
  id: 1,
  workspace_id: 1,
  asset_key: 'orders',
  name: '订单数据集',
  asset_type: 'dataset',
  description: '订单事实表',
  owner: '陈默',
  tags: [],
  config: {},
}

const datasource: DataAsset = {
  ...dataset,
  id: 2,
  asset_key: 'trino',
  name: 'Trino 数据源',
  asset_type: 'datasource',
}

const datasetBinding: DataAssetBinding = {
  environment: 'production',
  secret_ref: 'dwlle/production/orders',
  catalog: 'iceberg',
  database_name: 'curated',
  table_name: 'orders',
  connection_config: {},
}

const draftWorkflow: Workflow = {
  id: 9,
  tenant_id: 'tenant-a',
  workspace_id: 1,
  scenario_id: null,
  workflow_key: 'orders-quality',
  name: '订单转换与质量检查',
  description: 'Alpha P0',
  schedule: 'manual',
  owner: '陈默',
  environment: 'production',
  status: 'draft',
  current_version: 0,
  created_at: '2026-11-01T00:00:00',
  updated_at: '2026-11-01T00:00:00',
}

const notNullConfig = { rule: 'not_null' as const, dataset_asset_id: 1, column: 'id' }

function definition(config = notNullConfig): WorkflowDefinition {
  return {
    nodes: [
      { id: 'sql-1', type: 'trino_sql', name: 'Trino SQL 转换', config: { sql: 'SELECT 1 AS id', output_asset_id: null }, inputs: [], outputs: [] },
      { id: 'quality-1', type: 'quality_check', name: '质量检查', config, inputs: [1], outputs: [] },
    ],
    edges: [{ source: 'sql-1', target: 'quality-1' }],
  }
}

function workflowVersion(version: number, workflowDefinition = definition()): WorkflowVersion {
  return {
    id: 18 + version,
    workflow_id: 9,
    version,
    status: 'published',
    published_at: `2026-11-0${version + 1}T00:00:00Z`,
    external_workflow_code: 1000 + version,
    definition: workflowDefinition,
  }
}

const failedRun: Run = {
  id: 44,
  tenant_id: 'tenant-a',
  workspace_id: 1,
  workflow_id: 9,
  workflow_version_id: 20,
  status: 'failed',
  trigger_type: 'manual',
  attempt: 1,
  external_run_id: '44',
  error_summary: 'Trino SQL syntax error',
  created_at: '2026-11-02T01:00:00Z',
  started_at: '2026-11-02T01:00:01Z',
  finished_at: '2026-11-02T01:00:10Z',
  updated_at: '2026-11-02T01:00:10Z',
}

function body(init?: RequestInit): Record<string, unknown> {
  return JSON.parse(String(init?.body ?? '{}')) as Record<string, unknown>
}

function mockApi(
  handler: (url: string, init?: RequestInit) => Response | undefined,
  currentUser: typeof mockCurrentUser = mockCurrentUser,
) {
  vi.mocked(fetch).mockImplementation((input, init) => {
    const url = String(input)
    if (url === '/api/v1/auth/me') return Promise.resolve(jsonResponse(currentUser))
    if (url === '/api/v1/workspaces') return Promise.resolve(jsonResponse([workspace]))
    const response = handler(url, init)
    if (response) return Promise.resolve(response)
    return Promise.resolve(jsonResponse({ detail: `Unexpected request: ${url}` }, 404))
  })
}

async function renderApp() {
  const user = userEvent.setup()
  render(<App />)
  expect(await screen.findByRole('heading', { name: '工作台' })).toBeInTheDocument()
  await screen.findByRole('option', { name: workspace.name })
  return user
}

async function openWorkflowEditor(user: ReturnType<typeof userEvent.setup>) {
  await user.click(screen.getByRole('button', { name: '工作流' }))
  await user.click(await screen.findByRole('button', { name: '编辑' }))
  await screen.findByRole('heading', { name: draftWorkflow.name })
}

describe('Alpha P0 completion', () => {
  it('lets a Viewer read Dataset schema and preview through the selected environment binding', async () => {
    const viewer = { ...mockCurrentUser, tenants: [{ tenant_id: 'tenant-a', role: 'Viewer' as const }] }
    mockApi((url) => {
      if (url === '/api/v1/dataassets?workspace_id=1') return jsonResponse([dataset])
      if (url === '/api/v1/dataassets/1/bindings') return jsonResponse([datasetBinding])
      if (url === '/api/v1/dataassets/1/schema?environment=production') return jsonResponse({ columns: [{ name: 'id', type: 'integer', nullable: false }] })
      if (url === '/api/v1/dataassets/1/preview?environment=production&limit=2') return jsonResponse({ columns: [{ name: 'id', type: 'integer', nullable: false }], rows: [[42], [43]], row_count: 2 })
      return undefined
    }, viewer)
    const user = await renderApp()

    await user.click(screen.getByRole('button', { name: '数据资产' }))
    expect(screen.getByRole('button', { name: '创建资产' })).toBeDisabled()
    expect(await screen.findByLabelText('SecretRef')).toHaveAttribute('readonly')
    expect(screen.queryByRole('button', { name: '保存生产环境绑定' })).not.toBeInTheDocument()
    await user.click(await screen.findByRole('button', { name: '读取 Schema' }))
    expect(await screen.findByText('integer')).toBeInTheDocument()
    expect(screen.getByText('否')).toBeInTheDocument()
    await user.clear(screen.getByLabelText('预览行数'))
    await user.type(screen.getByLabelText('预览行数'), '2')
    await user.click(screen.getByRole('button', { name: '预览数据' }))

    expect(await screen.findByText('42')).toBeInTheDocument()
    expect(screen.getByText('43')).toBeInTheDocument()
    expect(fetch).toHaveBeenCalledWith('/api/v1/dataassets/1/schema?environment=production', expect.objectContaining({ method: 'GET' }))
    expect(fetch).toHaveBeenCalledWith('/api/v1/dataassets/1/preview?environment=production&limit=2', expect.objectContaining({ method: 'GET' }))
  })

  it('shows a returned DataSource connection failure without turning it into success', async () => {
    mockApi((url, init) => {
      if (url === '/api/v1/dataassets?workspace_id=1') return jsonResponse([datasource])
      if (url === '/api/v1/dataassets/2/bindings') return jsonResponse([{ ...datasetBinding, environment: 'production', connection_config: { host: 'trino', port: 8080 } }])
      if (url === '/api/v1/dataassets/2/connection-test?environment=production' && init?.method === 'POST') return jsonResponse({ status: 'failed', summary: 'Trino connection test failed' })
      return undefined
    })
    const user = await renderApp()

    await user.click(screen.getByRole('button', { name: '数据源' }))
    await user.click(await screen.findByRole('button', { name: '测试连接' }))

    expect(await screen.findByText('Trino connection test failed')).toBeInTheDocument()
    expect(screen.getByText('failed', { selector: '.status-badge' })).toBeInTheDocument()
    expect(screen.queryByText('succeeded', { selector: '.status-badge' })).not.toBeInTheDocument()
  })

  it('updates Workspace quota as Admin with the complete backend payload', async () => {
    const quota = { workspace_id: 1, max_concurrent_runs: 5, query_timeout_seconds: 30, max_result_rows: 1000, max_scan_bytes: 10737418240 }
    let updatePayload: Record<string, unknown> = {}
    mockApi((url, init) => {
      if (url === '/api/v1/workspaces/1/quota' && init?.method === 'GET') return jsonResponse(quota)
      if (url === '/api/v1/workspaces/1/quota' && init?.method === 'PUT') {
        updatePayload = body(init)
        return jsonResponse({ ...quota, max_concurrent_runs: 2 })
      }
      return undefined
    })
    const user = await renderApp()

    await user.click(screen.getByRole('button', { name: '工作空间设置' }))
    const concurrency = await screen.findByLabelText('最大并发运行数')
    await user.clear(concurrency)
    await user.type(concurrency, '2')
    await user.click(screen.getByRole('button', { name: '保存配额' }))

    expect(await screen.findByRole('status')).toHaveTextContent('工作空间配额已保存：最大并发运行 2')
    expect(updatePayload).toEqual({ max_concurrent_runs: 2, query_timeout_seconds: 30, max_result_rows: 1000, max_scan_bytes: 10737418240 })
  })

  it('keeps Workspace quota read-only for non-Admin roles', async () => {
    const developer = { ...mockCurrentUser, tenants: [{ tenant_id: 'tenant-a', role: 'Developer' as const }] }
    mockApi((url) => {
      if (url === '/api/v1/workspaces/1/quota') return jsonResponse({ workspace_id: 1, max_concurrent_runs: 5, query_timeout_seconds: 30, max_result_rows: 1000, max_scan_bytes: 10737418240 })
      return undefined
    }, developer)
    const user = await renderApp()

    await user.click(screen.getByRole('button', { name: '工作空间设置' }))

    expect(await screen.findByLabelText('最大并发运行数')).toHaveAttribute('readonly')
    expect(screen.getByLabelText('查询超时（秒）')).toHaveAttribute('readonly')
    expect(screen.getByLabelText('最大返回行数')).toHaveAttribute('readonly')
    expect(screen.getByLabelText('最大扫描字节数')).toHaveAttribute('readonly')
    expect(screen.getByText('Developer · 只读')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: '保存配额' })).not.toBeInTheDocument()
  })

  it.each<{
    rule: QualityRule
    expected: Record<string, unknown>
    configure?: (user: ReturnType<typeof userEvent.setup>) => Promise<void>
  }>([
    { rule: 'not_null', expected: notNullConfig },
    { rule: 'unique', expected: { rule: 'unique', dataset_asset_id: 1, column: 'id' } },
    {
      rule: 'row_count',
      expected: { rule: 'row_count', dataset_asset_id: 1, threshold: 10 },
      configure: async (user) => {
        await user.clear(screen.getByLabelText('最小行数'))
        await user.type(screen.getByLabelText('最小行数'), '10')
      },
    },
    {
      rule: 'freshness',
      expected: { rule: 'freshness', dataset_asset_id: 1, column: 'updated_at', lookback_seconds: 3600 },
      configure: async (user) => {
        await user.clear(screen.getByLabelText('时间戳字段'))
        await user.type(screen.getByLabelText('时间戳字段'), 'updated_at')
        await user.clear(screen.getByLabelText('新鲜度窗口（秒）'))
        await user.type(screen.getByLabelText('新鲜度窗口（秒）'), '3600')
      },
    },
  ])('publishes the $rule quality rule with only its required config', async ({ rule, expected, configure }) => {
    let publishPayload: Record<string, unknown> = {}
    mockApi((url, init) => {
      if (url === '/api/v1/workflows?workspace_id=1') return jsonResponse([draftWorkflow])
      if (url === '/api/v1/workflows/9') return jsonResponse(draftWorkflow)
      if (url === '/api/v1/workflows/9/versions') return jsonResponse([])
      if (url === '/api/v1/dataassets?workspace_id=1') return jsonResponse([dataset])
      if (url === '/api/v1/workflows/9/publish' && init?.method === 'POST') {
        publishPayload = body(init)
        return jsonResponse(workflowVersion(1))
      }
      return undefined
    })
    const user = await renderApp()
    await openWorkflowEditor(user)

    await user.selectOptions(screen.getByLabelText('质量规则'), rule)
    await user.selectOptions(screen.getByLabelText('质量检查数据集'), '1')
    if (configure) await configure(user)
    await user.click(screen.getByRole('button', { name: '发布工作流' }))

    expect(await screen.findByText('已发布 v1')).toBeInTheDocument()
    const publishedDefinition = publishPayload.definition as WorkflowDefinition
    expect(publishedDefinition.nodes[1].config).toEqual(expected)
  })

  it('disables a schedule and rolls back by creating a new published version', async () => {
    const scheduled = { ...draftWorkflow, status: 'published' as const, current_version: 2, schedule: '0 0 6 * * ? *' }
    let schedulePayload: Record<string, unknown> = {}
    let rollbackPayload: Record<string, unknown> = {}
    mockApi((url, init) => {
      if (url === '/api/v1/workflows?workspace_id=1') return jsonResponse([scheduled])
      if (url === '/api/v1/workflows/9') return jsonResponse(scheduled)
      if (url === '/api/v1/workflows/9/versions') return jsonResponse([workflowVersion(2), workflowVersion(1)])
      if (url === '/api/v1/dataassets?workspace_id=1') return jsonResponse([dataset])
      if (url === '/api/v1/workflows/9/schedule' && init?.method === 'PUT') {
        schedulePayload = body(init)
        return jsonResponse({ ...scheduled, schedule: 'manual' })
      }
      if (url === '/api/v1/workflows/9/rollback' && init?.method === 'POST') {
        rollbackPayload = body(init)
        return jsonResponse(workflowVersion(3, workflowVersion(1).definition))
      }
      return undefined
    })
    const user = await renderApp()
    await openWorkflowEditor(user)

    await user.click(screen.getByRole('button', { name: '停用调度并改为手动' }))
    expect(await screen.findByText('当前为手动运行，调度已停用。')).toBeInTheDocument()
    expect(schedulePayload).toEqual({ schedule: 'manual' })
    expect(screen.getByLabelText('回滚目标版本')).toHaveValue('1')
    await user.click(screen.getByRole('button', { name: '回滚并创建新版本' }))

    expect(await screen.findByText('已发布 v3')).toBeInTheDocument()
    expect(rollbackPayload).toEqual({ target_version: 1 })
  })

  it('creates a draft from the built-in trino-ctas-quality template', async () => {
    let templatePayload: Record<string, unknown> = {}
    const templateDefinition = definition()
    mockApi((url, init) => {
      if (url === '/api/v1/dataassets?workspace_id=1') return jsonResponse([dataset])
      if (url === '/api/v1/workflow-templates/trino-ctas-quality/workflows' && init?.method === 'POST') {
        templatePayload = body(init)
        return jsonResponse({ workflow: draftWorkflow, definition: templateDefinition }, 201)
      }
      if (url === '/api/v1/workflows/9') return jsonResponse(draftWorkflow)
      if (url === '/api/v1/workflows/9/versions') return jsonResponse([])
      return undefined
    })
    const user = await renderApp()

    await user.click(screen.getByRole('button', { name: '工作流模板' }))
    await user.click(screen.getByRole('button', { name: '使用内置模板' }))
    await user.type(screen.getByLabelText('工作流标识'), 'orders-quality')
    await user.type(screen.getByLabelText('名称'), '订单转换与质量检查')
    await user.selectOptions(screen.getByLabelText('输出数据集'), '1')
    await user.type(screen.getByLabelText('源表'), 'iceberg.raw.orders')
    await user.type(screen.getByLabelText('目标表'), 'iceberg.curated.orders')
    await user.type(screen.getByLabelText('非空检查字段'), 'id')
    await user.click(screen.getByRole('button', { name: '创建草稿工作流' }))

    expect(await screen.findByRole('heading', { name: draftWorkflow.name })).toBeInTheDocument()
    expect(screen.getByText('未发布')).toBeInTheDocument()
    expect(templatePayload).toEqual({
      workspace_id: 1,
      scenario_id: null,
      workflow_key: 'orders-quality',
      name: '订单转换与质量检查',
      description: '',
      schedule: 'manual',
      owner: '',
      environment: 'production',
      dataset_asset_id: 1,
      source_table: 'iceberg.raw.orders',
      target_table: 'iceberg.curated.orders',
      column: 'id',
    })
  })

  it('loads controlled logs and quality results, submits diagnosis feedback, and retries as a new run', async () => {
    const published = { ...draftWorkflow, status: 'published' as const, current_version: 2 }
    const reference = 'run:44:task:501'
    let feedbackPayload: Record<string, unknown> = {}
    mockApi((url, init) => {
      if (url === '/api/v1/runs?workspace_id=1') return jsonResponse([failedRun])
      if (url === '/api/v1/workflows?workspace_id=1') return jsonResponse([published])
      if (url === '/api/v1/runs/44/logs?limit=100') return jsonResponse({ run_id: 44, entries: [{ task_instance_id: 501, task_name: 'sql-1', state: 'FAILURE', started_at: null, finished_at: null, message: 'password="[REDACTED]"' }] })
      if (url === '/api/v1/runs/44/quality-results') return jsonResponse([{ id: 1, run_id: 44, node_id: 'quality-1', rule: 'not_null', dataset_asset_id: 1, status: 'failed', violation_count: 2, observed_value: '2 null rows', error_summary: 'not_null quality check failed', created_at: '2026-11-02T01:00:10Z', updated_at: '2026-11-02T01:00:10Z' }])
      if (url === '/api/v1/runs/44/diagnosis' && init?.method === 'GET') return jsonResponse({ summary: 'SQL parsing failed', category: 'execution_error', evidence: ['Trino syntax error'], root_cause_candidates: [{ cause: 'Inspect the SQL syntax', evidence_references: [reference] }], suggestions: ['Correct the SQL manually'], source: 'model', model_provider: 'bedrock', evidence_references: [reference], feedback: null })
      if (url === '/api/v1/runs/44/diagnosis/feedback' && init?.method === 'PUT') {
        feedbackPayload = body(init)
        return jsonResponse({ helpful: true, updated_at: '2026-11-02T01:02:00Z' })
      }
      if (url === '/api/v1/runs/44/retry' && init?.method === 'POST') return jsonResponse({ ...failedRun, id: 45, status: 'queued', trigger_type: 'retry', attempt: 2, error_summary: '', started_at: null, finished_at: null }, 201)
      return undefined
    })
    const user = await renderApp()

    await user.click(screen.getByRole('button', { name: '运行中心' }))
    await user.click(await screen.findByRole('button', { name: '读取脱敏日志' }))
    expect(await screen.findByText('password="[REDACTED]"')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: '读取质量结果' }))
    expect(await screen.findByText('2 null rows')).toBeInTheDocument()
    expect(screen.getByText('not_null quality check failed')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: '查看诊断' }))
    expect(await screen.findByText('Inspect the SQL syntax')).toBeInTheDocument()
    expect(screen.getByText('Trino syntax error')).toBeInTheDocument()
    expect(screen.getAllByText(reference).length).toBeGreaterThan(0)
    await user.click(screen.getByRole('button', { name: '有帮助' }))
    expect(await screen.findByText('已标记为有帮助')).toBeInTheDocument()
    expect(feedbackPayload).toEqual({ helpful: true })

    await user.click(screen.getByRole('button', { name: '按原版本重试' }))
    expect(await screen.findByRole('status')).toHaveTextContent('重试运行 #45 已创建，attempt=2，状态：queued')
    expect(fetch).toHaveBeenCalledWith('/api/v1/runs/44/retry', expect.objectContaining({ method: 'POST', body: '{}' }))
  })
})
