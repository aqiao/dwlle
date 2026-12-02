import { getAccessToken } from '../auth/oidc'
import type { CurrentUser } from '../auth/types'

export type Environment = 'development' | 'test' | 'production'
export type DataAssetType = 'datasource' | 'dataset' | 'file'
export type RunStatus = 'queued' | 'running' | 'succeeded' | 'failed' | 'cancelled'

export interface Workspace {
  id: number
  tenant_id: string
  workspace_key: string
  name: string
  description: string
  environment: Environment
  created_at: string
  updated_at: string
}

export interface DataAsset {
  id: number
  workspace_id: number
  asset_key: string
  name: string
  asset_type: DataAssetType
  description: string
  owner: string
  tags: string[]
  config: Record<string, unknown>
  created_at?: string
  updated_at?: string
}

export interface DataAssetCreate {
  workspace_id: number
  asset_key: string
  name: string
  asset_type: Exclude<DataAssetType, 'file'>
  description: string
  owner: string
  tags: string[]
  config: Record<string, unknown>
}

export interface DataAssetBinding {
  id?: number
  asset_id?: number
  environment: Environment
  secret_ref: string
  catalog: string
  database_name: string
  table_name: string
  connection_config: Record<string, unknown>
}

export interface DataAssetBindingInput {
  secret_ref?: string
  catalog?: string
  database_name?: string
  table_name?: string
  connection_config?: Record<string, unknown>
}

export interface DatasetColumn {
  name: string
  type: string
  nullable: boolean
}

export interface DatasetSchema {
  columns: DatasetColumn[]
}

export interface DatasetPreview {
  columns: DatasetColumn[]
  rows: unknown[][]
  row_count: number
}

export interface ConnectionTestResult {
  status: 'succeeded' | 'failed'
  summary: string
}

export interface WorkspaceQuota {
  workspace_id: number
  max_concurrent_runs: number
  query_timeout_seconds: number
  max_result_rows: number
  max_scan_bytes: number
}

export type WorkspaceQuotaUpdate = Omit<WorkspaceQuota, 'workspace_id'>

export type QualityRule = 'not_null' | 'unique' | 'row_count' | 'freshness'

export interface TrinoSqlNode {
  id: string
  type: 'trino_sql'
  name: string
  config: {
    sql: string
    output_asset_id: number | null
  }
  inputs: number[]
  outputs: number[]
}

export interface QualityCheckNode {
  id: string
  type: 'quality_check'
  name: string
  config: {
    rule: QualityRule
    dataset_asset_id: number
    column?: string
    threshold?: number
    lookback_seconds?: number
  }
  inputs: number[]
  outputs: number[]
}

export type WorkflowNode = TrinoSqlNode | QualityCheckNode

export interface WorkflowDefinition {
  nodes: WorkflowNode[]
  edges: Array<{ source: string; target: string }>
}

export interface Workflow {
  id: number
  tenant_id: string
  workspace_id: number
  scenario_id: number | null
  workflow_key: string
  name: string
  description: string
  schedule: string
  owner: string
  environment: Environment
  status: 'draft' | 'published' | 'paused'
  current_version: number
  created_at: string
  updated_at: string
}

export interface WorkflowCreate {
  workspace_id: number
  scenario_id: number | null
  workflow_key: string
  name: string
  description: string
  schedule: 'manual'
  owner: string
  environment: Environment
}

export interface TrinoCtasQualityTemplateCreate extends WorkflowCreate {
  dataset_asset_id: number
  source_table: string
  target_table: string
  column: string
}

export interface WorkflowFromTemplate {
  workflow: Workflow
  definition: WorkflowDefinition
}

export interface WorkflowVersion {
  id: number
  workflow_id: number
  version: number
  definition: WorkflowDefinition
  status: 'draft' | 'published' | 'archived'
  published_at: string
  external_workflow_code?: number | null
}

export interface Run {
  id: number
  tenant_id: string
  workspace_id: number
  workflow_id: number
  workflow_version_id: number
  status: RunStatus
  trigger_type: 'manual' | 'schedule' | 'retry'
  attempt: number
  external_run_id: string | null
  error_summary: string
  created_at: string
  started_at: string | null
  finished_at: string | null
  updated_at: string
}

export interface TaskLogEntry {
  task_instance_id: number
  task_name: string
  state: string
  started_at: string | null
  finished_at: string | null
  message: string
}

export interface RunLogs {
  run_id: number
  entries: TaskLogEntry[]
}

export interface QualityResult {
  id: number
  run_id: number
  node_id: string
  rule: QualityRule
  dataset_asset_id: number
  status: 'passed' | 'failed'
  violation_count: number | null
  observed_value: string | null
  error_summary: string
  created_at: string
  updated_at: string
}

export interface RootCauseCandidate {
  cause: string
  evidence_references: string[]
}

export interface DiagnosisFeedback {
  helpful: boolean
  updated_at: string
}

export interface RunDiagnosis {
  summary: string
  category: string
  evidence: string[]
  root_cause_candidates: RootCauseCandidate[]
  suggestions: string[]
  source: 'rule' | 'model'
  model_provider: string | null
  evidence_references: string[]
  feedback: DiagnosisFeedback | null
}

export interface QueryColumn {
  name: string
  type: string
}

export interface QueryResult {
  query_id: string
  status: 'succeeded' | 'failed'
  columns: QueryColumn[]
  rows: unknown[][]
  row_count: number
  error_summary: string
  elapsed_ms: number
  sql?: string
  created_at?: string
}

export interface QueryCreate {
  workspace_id: number
  environment: Environment
  sql: string
  max_rows: number
}

interface RequestOptions {
  method?: 'GET' | 'POST' | 'PUT'
  body?: unknown
}

export class ApiError extends Error {
  readonly status: number
  readonly code: string

  constructor(message: string, status: number, code = '') {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.code = code
  }
}

function errorMessage(body: unknown, status: number): { message: string; code: string } {
  if (body && typeof body === 'object') {
    const value = body as {
      detail?: unknown
      message?: unknown
      error?: { message?: unknown; code?: unknown }
    }
    if (typeof value.detail === 'string') return { message: value.detail, code: '' }
    if (Array.isArray(value.detail)) {
      const messages = value.detail.map((item) => {
        if (item && typeof item === 'object' && 'msg' in item) return String(item.msg)
        return String(item)
      })
      return { message: messages.join('；'), code: '' }
    }
    if (typeof value.error?.message === 'string') {
      return {
        message: value.error.message,
        code: typeof value.error.code === 'string' ? value.error.code : '',
      }
    }
    if (typeof value.message === 'string') return { message: value.message, code: '' }
  }
  return { message: `API 请求失败（HTTP ${status}）`, code: '' }
}

async function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const token = getAccessToken()
  const headers: Record<string, string> = token ? { Authorization: `Bearer ${token}` } : {}
  if (options.body !== undefined) headers['Content-Type'] = 'application/json'
  const response = await fetch(`/api/v1${path}`, {
    method: options.method ?? 'GET',
    headers,
    body: options.body === undefined ? undefined : JSON.stringify(options.body),
  })
  const body = response.status === 204 ? null : await response.json().catch(() => null)
  if (response.status === 401) window.dispatchEvent(new Event('dwlle:unauthorized'))
  if (!response.ok) {
    const error = errorMessage(body, response.status)
    throw new ApiError(error.message, response.status, error.code)
  }
  return body as T
}

function queryString(parameters: Record<string, string | number | undefined>): string {
  const search = new URLSearchParams()
  Object.entries(parameters).forEach(([key, value]) => {
    if (value !== undefined) search.set(key, String(value))
  })
  return search.toString()
}

export function getErrorMessage(error: unknown, fallback = '请求失败，请稍后重试'): string {
  return error instanceof Error && error.message ? error.message : fallback
}

export function getCurrentUser() {
  return request<CurrentUser>('/auth/me')
}

export function listWorkspaces() {
  return request<Workspace[]>('/workspaces')
}

export function listDataAssets(workspaceId: number) {
  return request<DataAsset[]>(`/dataassets?${queryString({ workspace_id: workspaceId })}`)
}

export function getDataAsset(assetId: number) {
  return request<DataAsset>(`/dataassets/${assetId}`)
}

export function createDataAsset(payload: DataAssetCreate) {
  return request<DataAsset>('/dataassets', { method: 'POST', body: payload })
}

export function listDataAssetBindings(assetId: number) {
  return request<DataAssetBinding[]>(`/dataassets/${assetId}/bindings`)
}

export function putDataAssetBinding(assetId: number, environment: Environment, payload: DataAssetBindingInput) {
  return request<DataAssetBinding>(`/dataassets/${assetId}/bindings/${environment}`, {
    method: 'PUT',
    body: payload,
  })
}

export function getDatasetSchema(assetId: number, environment: Environment) {
  return request<DatasetSchema>(`/dataassets/${assetId}/schema?${queryString({ environment })}`)
}

export function getDatasetPreview(assetId: number, environment: Environment, limit = 100) {
  return request<DatasetPreview>(`/dataassets/${assetId}/preview?${queryString({ environment, limit })}`)
}

export function testDataSourceConnection(assetId: number, environment: Environment) {
  return request<ConnectionTestResult>(`/dataassets/${assetId}/connection-test?${queryString({ environment })}`, {
    method: 'POST',
  })
}

export function getWorkspaceQuota(workspaceId: number) {
  return request<WorkspaceQuota>(`/workspaces/${workspaceId}/quota`)
}

export function updateWorkspaceQuota(workspaceId: number, payload: WorkspaceQuotaUpdate) {
  return request<WorkspaceQuota>(`/workspaces/${workspaceId}/quota`, { method: 'PUT', body: payload })
}

export function listWorkflows(workspaceId: number) {
  return request<Workflow[]>(`/workflows?${queryString({ workspace_id: workspaceId })}`)
}

export function getWorkflow(workflowId: number) {
  return request<Workflow>(`/workflows/${workflowId}`)
}

export function createWorkflow(payload: WorkflowCreate) {
  return request<Workflow>('/workflows', { method: 'POST', body: payload })
}

export function listWorkflowVersions(workflowId: number) {
  return request<WorkflowVersion[]>(`/workflows/${workflowId}/versions`)
}

export function publishWorkflow(workflowId: number, definition: WorkflowDefinition) {
  return request<WorkflowVersion>(`/workflows/${workflowId}/publish`, {
    method: 'POST',
    body: { definition },
  })
}

export function createWorkflowFromTrinoCtasQualityTemplate(payload: TrinoCtasQualityTemplateCreate) {
  return request<WorkflowFromTemplate>('/workflow-templates/trino-ctas-quality/workflows', {
    method: 'POST',
    body: payload,
  })
}

export function setWorkflowSchedule(workflowId: number, schedule: string) {
  return request<Workflow>(`/workflows/${workflowId}/schedule`, {
    method: 'PUT',
    body: { schedule },
  })
}

export function rollbackWorkflow(workflowId: number, targetVersion: number) {
  return request<WorkflowVersion>(`/workflows/${workflowId}/rollback`, {
    method: 'POST',
    body: { target_version: targetVersion },
  })
}

export function createRun(workflowId: number) {
  return request<Run>(`/workflows/${workflowId}/runs`, { method: 'POST', body: {} })
}

export function listRuns(workspaceId: number, workflowId?: number) {
  return request<Run[]>(`/runs?${queryString({ workspace_id: workspaceId, workflow_id: workflowId })}`)
}

export function getRun(runId: number) {
  return request<Run>(`/runs/${runId}`)
}

export function syncRun(runId: number) {
  return request<Run>(`/runs/${runId}/sync`, { method: 'POST', body: {} })
}

export function retryRun(runId: number) {
  return request<Run>(`/runs/${runId}/retry`, { method: 'POST', body: {} })
}

export function getRunLogs(runId: number, limit = 100) {
  return request<RunLogs>(`/runs/${runId}/logs?${queryString({ limit })}`)
}

export function listRunQualityResults(runId: number) {
  return request<QualityResult[]>(`/runs/${runId}/quality-results`)
}

export function getRunDiagnosis(runId: number) {
  return request<RunDiagnosis>(`/runs/${runId}/diagnosis`)
}

export function updateRunDiagnosisFeedback(runId: number, helpful: boolean) {
  return request<DiagnosisFeedback>(`/runs/${runId}/diagnosis/feedback`, {
    method: 'PUT',
    body: { helpful },
  })
}

export function executeQuery(payload: QueryCreate) {
  return request<QueryResult>('/queries', { method: 'POST', body: payload })
}

export function listQueries(workspaceId: number) {
  return request<QueryResult[]>(`/queries?${queryString({ workspace_id: workspaceId })}`)
}
