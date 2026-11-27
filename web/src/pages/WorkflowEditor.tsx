import { useCallback, useEffect, useRef, useState, type FormEvent } from 'react'
import {
  createRun,
  getErrorMessage,
  getWorkflow,
  listDataAssets,
  listWorkflowVersions,
  publishWorkflow,
  type DataAsset,
  type Run,
  type Workflow,
  type WorkflowDefinition,
  type WorkflowVersion,
} from '../api/client'
import { Icon } from '../components/Icon'
import { Button, Card, StatusBadge, Tag } from '../components/UI'
import { useWorkspace } from '../workspace/useWorkspace'

interface WorkflowEditorProps {
  workflowId: string
  onBack: () => void
  onNotify: (message: string) => void
}

export function WorkflowEditor({ workflowId, onBack, onNotify }: WorkflowEditorProps) {
  const { workspaceId, loading: workspaceLoading } = useWorkspace()
  const numericId = Number(workflowId)
  const loadSequence = useRef(0)
  const [workflow, setWorkflow] = useState<Workflow | null>(null)
  const [version, setVersion] = useState<WorkflowVersion | null>(null)
  const [datasets, setDatasets] = useState<DataAsset[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [sqlName, setSqlName] = useState('Trino SQL 转换')
  const [sql, setSql] = useState('SELECT 1 AS id')
  const [outputAssetId, setOutputAssetId] = useState<number | null>(null)
  const [qualityName, setQualityName] = useState('主键非空检查')
  const [qualityAssetId, setQualityAssetId] = useState<number | null>(null)
  const [column, setColumn] = useState('id')
  const [publishing, setPublishing] = useState(false)
  const [publishError, setPublishError] = useState('')
  const [running, setRunning] = useState(false)
  const [runError, setRunError] = useState('')
  const [lastRun, setLastRun] = useState<Run | null>(null)

  const load = useCallback(async () => {
    await Promise.resolve()
    const requestId = ++loadSequence.current
    if (!workspaceId || !Number.isInteger(numericId) || numericId <= 0) {
      setWorkflow(null)
      setError('工作流 ID 无效或尚未选择工作空间')
      setLoading(false)
      return
    }
    setLoading(true)
    setError('')
    try {
      const [workflowData, versions, assets] = await Promise.all([
        getWorkflow(numericId),
        listWorkflowVersions(numericId),
        listDataAssets(workspaceId),
      ])
      if (requestId !== loadSequence.current) return
      const latest = versions[0] ?? null
      const sqlNode = latest?.definition.nodes.find((node) => node.type === 'trino_sql')
      const qualityNode = latest?.definition.nodes.find((node) => node.type === 'quality_check')
      setWorkflow(workflowData)
      setVersion(latest)
      setDatasets(assets.filter((asset) => asset.asset_type === 'dataset'))
      if (sqlNode) {
        setSqlName(sqlNode.name)
        setSql(sqlNode.config.sql)
        setOutputAssetId(sqlNode.config.output_asset_id)
      }
      if (qualityNode) {
        setQualityName(qualityNode.name)
        setQualityAssetId(qualityNode.config.dataset_asset_id)
        setColumn(qualityNode.config.column)
      }
    } catch (cause) {
      if (requestId !== loadSequence.current) return
      setWorkflow(null)
      setError(getErrorMessage(cause, '无法加载工作流'))
    } finally {
      if (requestId === loadSequence.current) setLoading(false)
    }
  }, [numericId, workspaceId])

  useEffect(() => {
    void Promise.resolve().then(load)
  }, [load])

  const buildDefinition = (): WorkflowDefinition | null => {
    if (!sql.trim() || !qualityAssetId || !column.trim()) return null
    return {
      nodes: [
        {
          id: 'sql-1',
          type: 'trino_sql',
          name: sqlName.trim(),
          config: { sql: sql.trim(), output_asset_id: outputAssetId },
          inputs: [],
          outputs: outputAssetId ? [outputAssetId] : [],
        },
        {
          id: 'quality-1',
          type: 'quality_check',
          name: qualityName.trim(),
          config: { rule: 'not_null', dataset_asset_id: qualityAssetId, column: column.trim() },
          inputs: [qualityAssetId],
          outputs: [],
        },
      ],
      edges: [{ source: 'sql-1', target: 'quality-1' }],
    }
  }

  const publish = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    const definition = buildDefinition()
    if (!definition) {
      setPublishError('请填写 SQL、质量检查数据集和字段。')
      return
    }
    setPublishing(true)
    setPublishError('')
    setRunError('')
    try {
      const published = await publishWorkflow(numericId, definition)
      setVersion(published)
      setWorkflow((current) => current ? { ...current, current_version: published.version, status: 'published' } : current)
      setLastRun(null)
      onNotify(`工作流 v${published.version} 已发布`)
    } catch (cause) {
      setPublishError(getErrorMessage(cause, '发布工作流失败'))
    } finally {
      setPublishing(false)
    }
  }

  const run = async () => {
    setRunning(true)
    setRunError('')
    try {
      const created = await createRun(numericId)
      setLastRun(created)
      onNotify(`运行 #${created.id} 已创建，当前状态：${created.status}`)
    } catch (cause) {
      setRunError(getErrorMessage(cause, '创建手动运行失败'))
    } finally {
      setRunning(false)
    }
  }

  if (workspaceLoading || loading) return <Card className="empty-state" role="status">正在加载工作流定义…</Card>
  if (error || !workflow) return <Card className="empty-state"><div className="inline-alert" role="alert">{error || '工作流不存在'}</div><Button icon="back" onClick={onBack}>返回工作流列表</Button></Card>

  return (
    <div className="page workflow-form-page">
      <div className="page-header">
        <div><button className="back-link" onClick={onBack}><Icon name="back" size={16} />返回工作流列表</button><div className="editor-name"><h1>{workflow.name}</h1><StatusBadge status={workflow.status === 'published' ? 'success' : workflow.status === 'paused' ? 'paused' : 'draft'} label={workflow.current_version > 0 ? `已发布 v${workflow.current_version}` : '未发布'} /></div><p>{workflow.description || workflow.workflow_key} · ID {workflow.id} · 环境 {workflow.environment}</p></div>
        <div className="page-actions"><Button icon="play" disabled={workflow.current_version === 0 || running} onClick={() => { void run() }}>{running ? '正在创建运行…' : '手动运行'}</Button></div>
      </div>
      {runError && <div className="inline-alert" role="alert">{runError}</div>}
      {lastRun && <Card className="run-created-note" role="status">运行 #{lastRun.id} 已创建，后端返回状态为 <strong>{lastRun.status}</strong>。请在运行中心同步执行状态。</Card>}
      <form onSubmit={publish}>
        <div className="workflow-form-flow">
          <Card className="node-form-card"><div className="card-header"><div><h2>1. Trino SQL</h2><p>sql-1 · trino_sql</p></div><Tag tone="blue">转换</Tag></div><div className="integration-form">
            <label>节点名称<input aria-label="SQL 节点名称" required value={sqlName} onChange={(event) => setSqlName(event.target.value)} /></label>
            <label>SQL 语句<textarea className="workflow-sql-input" aria-label="工作流 SQL" required value={sql} onChange={(event) => setSql(event.target.value)} /></label>
            <label>输出数据集（可选）<select aria-label="输出数据集" value={outputAssetId ?? ''} onChange={(event) => setOutputAssetId(event.target.value ? Number(event.target.value) : null)}><option value="">不指定输出资产</option>{datasets.map((asset) => <option key={asset.id} value={asset.id}>{asset.name}（ID {asset.id}）</option>)}</select></label>
          </div></Card>
          <div className="form-flow-connector" aria-label="SQL 完成后执行质量检查"><Icon name="chevron" /></div>
          <Card className="node-form-card"><div className="card-header"><div><h2>2. 非空质量检查</h2><p>quality-1 · quality_check · not_null</p></div><Tag>质量</Tag></div><div className="integration-form">
            <label>节点名称<input aria-label="质量节点名称" required value={qualityName} onChange={(event) => setQualityName(event.target.value)} /></label>
            <label>目标数据集<select aria-label="质量检查数据集" required value={qualityAssetId ?? ''} onChange={(event) => setQualityAssetId(event.target.value ? Number(event.target.value) : null)}><option value="">请选择数据集</option>{datasets.map((asset) => <option key={asset.id} value={asset.id}>{asset.name}（ID {asset.id}）</option>)}</select></label>
            <label>非空字段<input aria-label="非空字段" required value={column} onChange={(event) => setColumn(event.target.value)} placeholder="例如 id" /></label>
            {datasets.length === 0 && <p className="form-help">当前工作空间没有数据集，请先在数据资产页创建。</p>}
          </div></Card>
        </div>
        {publishError && <div className="inline-alert" role="alert">{publishError}</div>}
        <Card className="publish-bar"><div><strong>发布新的不可变版本</strong><p>后端将校验两个节点及其依赖，并负责编译与执行映射；前端不预判执行结果。</p>{version?.external_workflow_code && <small>外部工作流编码：{version.external_workflow_code}</small>}</div><Button type="submit" variant="primary" icon="check" disabled={publishing || !qualityAssetId}>{publishing ? '正在发布…' : '发布工作流'}</Button></Card>
      </form>
    </div>
  )
}
