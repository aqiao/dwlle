import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import App from '../App'
import type { DataAsset, DataAssetBinding, QueryResult, Run, Workflow, WorkflowVersion, Workspace } from '../api/client'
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
  tags: ['orders'],
  config: {},
}

const draftWorkflow: Workflow = {
  id: 9,
  tenant_id: 'tenant-a',
  workspace_id: 1,
  scenario_id: null,
  workflow_key: 'orders-quality',
  name: '订单转换与质量检查',
  description: '最小闭环',
  schedule: 'manual',
  owner: '陈默',
  environment: 'production',
  status: 'draft',
  current_version: 0,
  created_at: '2026-11-01T00:00:00',
  updated_at: '2026-11-01T00:00:00',
}

const publishedVersion: WorkflowVersion = {
  id: 19,
  workflow_id: 9,
  version: 1,
  status: 'published',
  published_at: '2026-11-02T00:00:00',
  external_workflow_code: 'ds-1001',
  definition: {
    nodes: [
      { id: 'sql-1', type: 'trino_sql', name: 'Trino SQL 转换', config: { sql: 'SELECT 1 AS id', output_asset_id: null }, inputs: [], outputs: [] },
      { id: 'quality-1', type: 'quality_check', name: '主键非空检查', config: { rule: 'not_null', dataset_asset_id: 1, column: 'id' }, inputs: [1], outputs: [] },
    ],
    edges: [{ source: 'sql-1', target: 'quality-1' }],
  },
}

const failedRun: Run = {
  id: 44,
  tenant_id: 'tenant-a',
  workspace_id: 1,
  workflow_id: 9,
  workflow_version_id: 19,
  status: 'failed',
  trigger_type: 'manual',
  attempt: 1,
  external_run_id: 'ds-run-44',
  error_summary: 'DS 执行失败：连接或 SQL 错误',
  created_at: '2026-11-02T01:00:00Z',
  started_at: '2026-11-02T01:00:01Z',
  finished_at: '2026-11-02T01:00:10Z',
  updated_at: '2026-11-02T01:00:10Z',
}

function mockApi(
  handler: (url: string, init?: RequestInit) => Response | undefined,
  workspaces = [workspace],
) {
  vi.mocked(fetch).mockImplementation((input, init) => {
    const url = String(input)
    if (url === '/api/v1/auth/me') return Promise.resolve(jsonResponse(mockCurrentUser))
    if (url === '/api/v1/workspaces') return Promise.resolve(jsonResponse(workspaces))
    const response = handler(url, init)
    if (response) return Promise.resolve(response)
    return Promise.resolve(jsonResponse({ detail: `Unexpected request: ${url}` }, 404))
  })
}

function body(init?: RequestInit): Record<string, unknown> {
  return JSON.parse(String(init?.body ?? '{}')) as Record<string, unknown>
}

async function renderApp() {
  const user = userEvent.setup()
  render(<App />)
  expect(await screen.findByRole('heading', { name: '工作台' })).toBeInTheDocument()
  await screen.findByRole('option', { name: workspace.name })
  return user
}

describe('Alpha API main path', () => {
  it('reloads workflow data when the selected Workspace changes', async () => {
    const financeWorkspace: Workspace = { ...workspace, id: 2, workspace_key: 'finance', name: '财务数据中心' }
    mockApi((url) => {
      if (url === '/api/v1/workflows?workspace_id=1') return jsonResponse([])
      if (url === '/api/v1/workflows?workspace_id=2') return jsonResponse([{ ...draftWorkflow, id: 10, workspace_id: 2, name: '财务质量检查' }])
      return undefined
    }, [workspace, financeWorkspace])
    const user = await renderApp()

    await user.click(screen.getByRole('button', { name: '工作流' }))
    expect(await screen.findByText('当前工作空间还没有工作流')).toBeInTheDocument()
    await user.selectOptions(screen.getByRole('combobox', { name: '切换工作空间' }), '2')

    expect(await screen.findByText('财务质量检查')).toBeInTheDocument()
    expect(fetch).toHaveBeenCalledWith('/api/v1/workflows?workspace_id=2', expect.objectContaining({ method: 'GET' }))
  })

  it('creates a dataset and saves its production binding with real payloads', async () => {
    let createPayload: Record<string, unknown> = {}
    let bindingPayload: Record<string, unknown> = {}
    const binding: DataAssetBinding = {
      environment: 'production',
      secret_ref: 'dwlle/production/orders',
      catalog: 'iceberg',
      database_name: 'curated',
      table_name: 'orders',
      connection_config: {},
    }
    mockApi((url, init) => {
      if (url === '/api/v1/dataassets?workspace_id=1' && init?.method === 'GET') return jsonResponse([])
      if (url === '/api/v1/dataassets' && init?.method === 'POST') {
        createPayload = body(init)
        return jsonResponse(dataset, 201)
      }
      if (url === '/api/v1/dataassets/1/bindings') return jsonResponse([])
      if (url === '/api/v1/dataassets/1/bindings/production' && init?.method === 'PUT') {
        bindingPayload = body(init)
        return jsonResponse(binding)
      }
      return undefined
    })
    const user = await renderApp()

    await user.click(screen.getByRole('button', { name: '数据资产' }))
    expect(await screen.findByText('当前工作空间还没有数据资产')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: '创建资产' }))
    await user.type(screen.getByLabelText('资产标识'), 'orders')
    await user.type(screen.getByLabelText('名称'), '订单数据集')
    await user.type(screen.getByLabelText('负责人'), '陈默')
    await user.type(screen.getByLabelText('标签（逗号分隔）'), 'orders')
    await user.click(screen.getByRole('button', { name: '确认创建' }))

    expect(await screen.findByRole('button', { name: '保存生产环境绑定' })).toBeInTheDocument()
    expect(createPayload).toMatchObject({ workspace_id: 1, asset_key: 'orders', name: '订单数据集', asset_type: 'dataset', tags: ['orders'] })
    await user.type(screen.getByLabelText('SecretRef'), 'dwlle/production/orders')
    await user.type(screen.getByLabelText('Catalog'), 'iceberg')
    await user.type(screen.getByLabelText('数据库'), 'curated')
    await user.type(screen.getByLabelText('数据表'), 'orders')
    await user.click(screen.getByRole('button', { name: '保存生产环境绑定' }))

    expect(await screen.findByRole('status')).toHaveTextContent('已保存生产环境绑定')
    expect(bindingPayload).toEqual({
      secret_ref: 'dwlle/production/orders',
      catalog: 'iceberg',
      database_name: 'curated',
      table_name: 'orders',
      connection_config: {},
    })
  })

  it('creates a datasource and binds its development connection independently', async () => {
    const datasource: DataAsset = { ...dataset, id: 2, asset_key: 'trino', name: 'Trino 数据源', asset_type: 'datasource', tags: [] }
    let bindingPath = ''
    let bindingPayload: Record<string, unknown> = {}
    mockApi((url, init) => {
      if (url === '/api/v1/dataassets?workspace_id=1' && init?.method === 'GET') return jsonResponse([])
      if (url === '/api/v1/dataassets' && init?.method === 'POST') return jsonResponse(datasource, 201)
      if (url === '/api/v1/dataassets/2/bindings') return jsonResponse([])
      if (url === '/api/v1/dataassets/2/bindings/development' && init?.method === 'PUT') {
        bindingPath = url
        bindingPayload = body(init)
        return jsonResponse({ environment: 'development', secret_ref: 'dwlle/development/trino', catalog: '', database_name: '', table_name: '', connection_config: { host: 'trino', port: 8080 } })
      }
      return undefined
    })
    const user = await renderApp()

    await user.selectOptions(screen.getByRole('combobox', { name: '切换环境' }), 'development')
    await user.click(screen.getByRole('button', { name: '数据源' }))
    await user.click(screen.getByRole('button', { name: '创建数据源' }))
    await user.type(screen.getByLabelText('资产标识'), 'trino')
    await user.type(screen.getByLabelText('名称'), 'Trino 数据源')
    await user.click(screen.getByRole('button', { name: '确认创建' }))
    await user.type(await screen.findByLabelText('SecretRef'), 'dwlle/development/trino')
    await user.type(screen.getByLabelText('主机'), 'trino')
    await user.click(screen.getByRole('button', { name: '保存开发环境绑定' }))

    expect(await screen.findByRole('status')).toHaveTextContent('已保存开发环境绑定')
    expect(bindingPath).toBe('/api/v1/dataassets/2/bindings/development')
    expect(bindingPayload).toMatchObject({ secret_ref: 'dwlle/development/trino', connection_config: { host: 'trino', port: 8080 } })
  })

  it('creates, edits, publishes, and queues a two-node workflow', async () => {
    let publishPayload: Record<string, unknown> = {}
    mockApi((url, init) => {
      if (url === '/api/v1/workflows?workspace_id=1' && init?.method === 'GET') return jsonResponse([])
      if (url === '/api/v1/workflows' && init?.method === 'POST') return jsonResponse(draftWorkflow, 201)
      if (url === '/api/v1/workflows/9' && init?.method === 'GET') return jsonResponse(draftWorkflow)
      if (url === '/api/v1/workflows/9/versions') return jsonResponse([])
      if (url === '/api/v1/dataassets?workspace_id=1') return jsonResponse([dataset])
      if (url === '/api/v1/workflows/9/publish' && init?.method === 'POST') {
        publishPayload = body(init)
        return jsonResponse(publishedVersion)
      }
      if (url === '/api/v1/workflows/9/runs' && init?.method === 'POST') return jsonResponse({ ...failedRun, status: 'queued', external_run_id: null, error_summary: '', started_at: null, finished_at: null }, 201)
      return undefined
    })
    const user = await renderApp()

    await user.click(screen.getByRole('button', { name: '工作流' }))
    expect(await screen.findByText('当前工作空间还没有工作流')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: '新建工作流' }))
    await user.type(screen.getByLabelText('工作流标识'), 'orders-quality')
    await user.type(screen.getByLabelText('名称'), '订单转换与质量检查')
    await user.type(screen.getByLabelText('负责人'), '陈默')
    await user.click(screen.getByRole('button', { name: '创建并编辑' }))

    expect(await screen.findByRole('heading', { name: draftWorkflow.name })).toBeInTheDocument()
    await user.selectOptions(screen.getByLabelText('质量检查数据集'), '1')
    await user.click(screen.getByRole('button', { name: '发布工作流' }))
    expect(await screen.findByText('已发布 v1')).toBeInTheDocument()
    const definition = publishPayload.definition as WorkflowVersion['definition']
    expect(definition.nodes.map((node) => node.type)).toEqual(['trino_sql', 'quality_check'])
    expect(definition.nodes[1].config).toEqual({ rule: 'not_null', dataset_asset_id: 1, column: 'id' })
    expect(definition.edges).toEqual([{ source: 'sql-1', target: 'quality-1' }])

    await user.click(screen.getByRole('button', { name: '手动运行' }))
    expect((await screen.findAllByText(/运行 #44 已创建/)).length).toBeGreaterThan(0)
    expect(screen.getByText('queued', { selector: 'strong' })).toBeInTheDocument()
    expect(screen.queryByText('succeeded')).not.toBeInTheDocument()
  })

  it('surfaces workflow validation errors from the backend', async () => {
    mockApi((url, init) => {
      if (url === '/api/v1/workflows?workspace_id=1') return jsonResponse([draftWorkflow])
      if (url === '/api/v1/workflows/9') return jsonResponse(draftWorkflow)
      if (url === '/api/v1/workflows/9/versions') return jsonResponse([])
      if (url === '/api/v1/dataassets?workspace_id=1') return jsonResponse([dataset])
      if (url === '/api/v1/workflows/9/publish' && init?.method === 'POST') return jsonResponse({ detail: '质量规则无效' }, 422)
      return undefined
    })
    const user = await renderApp()

    await user.click(screen.getByRole('button', { name: '工作流' }))
    await user.click(await screen.findByRole('button', { name: '编辑' }))
    await user.selectOptions(await screen.findByLabelText('质量检查数据集'), '1')
    await user.click(screen.getByRole('button', { name: '发布工作流' }))

    expect(await screen.findByRole('alert')).toHaveTextContent('质量规则无效')
    expect(screen.queryByText('已发布 v1')).not.toBeInTheDocument()
  })

  it('syncs a run and renders rule diagnosis evidence and suggestions', async () => {
    mockApi((url, init) => {
      if (url === '/api/v1/runs?workspace_id=1') return jsonResponse([failedRun])
      if (url === '/api/v1/workflows?workspace_id=1') return jsonResponse([{ ...draftWorkflow, status: 'published', current_version: 1 }])
      if (url === '/api/v1/runs/44/sync' && init?.method === 'POST') return jsonResponse({ ...failedRun, status: 'running', finished_at: null, error_summary: '' })
      if (url === '/api/v1/runs/44/diagnosis') return jsonResponse({
        summary: 'DS 执行失败：连接或 SQL 错误',
        category: 'execution_error',
        evidence: ['脱敏后的错误摘要'],
        suggestions: ['检查 SQL、DataAssetBinding 和数据平面连接'],
        source: 'rule',
      })
      return undefined
    })
    const user = await renderApp()

    await user.click(screen.getByRole('button', { name: '运行中心' }))
    expect(await screen.findByText('DS 执行失败：连接或 SQL 错误')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: '同步状态' }))
    expect(await screen.findByRole('status')).toHaveTextContent('运行 #44 已同步，状态：running')
    await user.click(screen.getByRole('button', { name: '查看规则诊断' }))

    expect(await screen.findByText('脱敏后的错误摘要')).toBeInTheDocument()
    expect(screen.getByText('检查 SQL、DataAssetBinding 和数据平面连接')).toBeInTheDocument()
    expect(screen.getByText('execution_error')).toBeInTheDocument()
    expect(screen.getByText('规则诊断', { selector: 'strong' })).toBeInTheDocument()
  })

  it('executes SELECT through the query contract and renders returned rows', async () => {
    let queryPayload: Record<string, unknown> = {}
    const result: QueryResult = {
      query_id: 'trino-query-1',
      status: 'succeeded',
      columns: [{ name: 'id', type: 'integer' }],
      rows: [[42]],
      row_count: 1,
      error_summary: '',
      elapsed_ms: 12,
    }
    mockApi((url, init) => {
      if (url === '/api/v1/queries?workspace_id=1') return jsonResponse([])
      if (url === '/api/v1/queries' && init?.method === 'POST') {
        queryPayload = body(init)
        return jsonResponse(result)
      }
      return undefined
    })
    const user = await renderApp()

    await user.click(screen.getByRole('button', { name: 'SQL 工作台' }))
    await user.click(screen.getByRole('button', { name: '运行查询' }))

    expect(await screen.findByText('42')).toBeInTheDocument()
    expect(screen.getByText('integer')).toBeInTheDocument()
    expect(screen.getByText('trino-query-1')).toBeInTheDocument()
    expect(queryPayload).toEqual({ workspace_id: 1, environment: 'production', sql: 'SELECT 1 AS id', max_rows: 100 })
  })

  it('shows failed query responses without treating them as successful execution', async () => {
    mockApi((url, init) => {
      if (url === '/api/v1/queries?workspace_id=1') return jsonResponse([])
      if (url === '/api/v1/queries' && init?.method === 'POST') return jsonResponse({
        query_id: 'trino-query-failed',
        status: 'failed',
        columns: [],
        rows: [],
        row_count: 0,
        error_summary: 'Trino 查询失败：表不存在',
        elapsed_ms: 8,
      })
      return undefined
    })
    const user = await renderApp()

    await user.click(screen.getByRole('button', { name: 'SQL 工作台' }))
    await user.click(screen.getByRole('button', { name: '运行查询' }))

    expect(await screen.findByRole('alert')).toHaveTextContent('Trino 查询失败：表不存在')
    expect(screen.getByText('failed')).toBeInTheDocument()
    expect(screen.queryByText('succeeded')).not.toBeInTheDocument()
    expect(screen.queryByRole('columnheader')).not.toBeInTheDocument()
  })

  it('displays query API errors without fabricating a result grid', async () => {
    mockApi((url, init) => {
      if (url === '/api/v1/queries?workspace_id=1') return jsonResponse([])
      if (url === '/api/v1/queries' && init?.method === 'POST') return jsonResponse({ detail: '仅允许单条 SELECT 或 WITH 查询' }, 400)
      return undefined
    })
    const user = await renderApp()

    await user.click(screen.getByRole('button', { name: 'SQL 工作台' }))
    await user.click(screen.getByRole('button', { name: '运行查询' }))

    expect(await screen.findByRole('alert')).toHaveTextContent('仅允许单条 SELECT 或 WITH 查询')
    expect(screen.queryByRole('columnheader')).not.toBeInTheDocument()
    expect(screen.queryByText('succeeded')).not.toBeInTheDocument()
  })
})
