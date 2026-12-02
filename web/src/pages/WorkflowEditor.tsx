import { useCallback, useEffect, useRef, useState, type FormEvent } from 'react'
import {
  createRun,
  getErrorMessage,
  getWorkflow,
  listDataAssets,
  listWorkflowVersions,
  publishWorkflow,
  rollbackWorkflow,
  setWorkflowSchedule,
  type DataAsset,
  type QualityCheckNode,
  type QualityRule,
  type Run,
  type Workflow,
  type WorkflowDefinition,
  type WorkflowVersion,
} from '../api/client'
import { hasWorkspaceRole } from '../auth/roles'
import { useAuth } from '../auth/useAuth'
import { Icon } from '../components/Icon'
import { Button, Card, StatusBadge, Tag } from '../components/UI'
import { useWorkspace } from '../workspace/useWorkspace'

interface WorkflowEditorProps {
  workflowId: string
  onBack: () => void
  onNotify: (message: string) => void
}

const qualityRuleLabels: Record<QualityRule, string> = {
  not_null: '非空',
  unique: '唯一',
  row_count: '行数阈值',
  freshness: '新鲜度',
}

export function WorkflowEditor({ workflowId, onBack, onNotify }: WorkflowEditorProps) {
  const { workspaceId, currentWorkspace, loading: workspaceLoading } = useWorkspace()
  const { user } = useAuth()
  const canEdit = hasWorkspaceRole(user, currentWorkspace, 'Developer')
  const numericId = Number(workflowId)
  const loadSequence = useRef(0)
  const [workflow, setWorkflow] = useState<Workflow | null>(null)
  const [version, setVersion] = useState<WorkflowVersion | null>(null)
  const [versions, setVersions] = useState<WorkflowVersion[]>([])
  const [datasets, setDatasets] = useState<DataAsset[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [sqlName, setSqlName] = useState('Trino SQL 转换')
  const [sql, setSql] = useState('SELECT 1 AS id')
  const [outputAssetId, setOutputAssetId] = useState<number | null>(null)
  const [qualityName, setQualityName] = useState('主键非空检查')
  const [qualityAssetId, setQualityAssetId] = useState<number | null>(null)
  const [qualityRule, setQualityRule] = useState<QualityRule>('not_null')
  const [column, setColumn] = useState('id')
  const [threshold, setThreshold] = useState(0)
  const [lookbackSeconds, setLookbackSeconds] = useState(86400)
  const [publishing, setPublishing] = useState(false)
  const [publishError, setPublishError] = useState('')
  const [running, setRunning] = useState(false)
  const [runError, setRunError] = useState('')
  const [lastRun, setLastRun] = useState<Run | null>(null)
  const [scheduleInput, setScheduleInput] = useState('manual')
  const [scheduleSaving, setScheduleSaving] = useState(false)
  const [scheduleError, setScheduleError] = useState('')
  const [rollbackTarget, setRollbackTarget] = useState<number | null>(null)
  const [rollingBack, setRollingBack] = useState(false)
  const [rollbackError, setRollbackError] = useState('')

  const populateVersion = useCallback((latest: WorkflowVersion) => {
    const sqlNode = latest.definition.nodes.find((node) => node.type === 'trino_sql')
    const qualityNode = latest.definition.nodes.find((node) => node.type === 'quality_check')
    if (sqlNode) {
      setSqlName(sqlNode.name)
      setSql(sqlNode.config.sql)
      setOutputAssetId(sqlNode.config.output_asset_id)
    }
    if (qualityNode) {
      setQualityName(qualityNode.name)
      setQualityAssetId(qualityNode.config.dataset_asset_id)
      setQualityRule(qualityNode.config.rule)
      setColumn(qualityNode.config.column ?? '')
      setThreshold(qualityNode.config.threshold ?? 0)
      setLookbackSeconds(qualityNode.config.lookback_seconds ?? 86400)
    }
  }, [])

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
      const [workflowData, versionData, assets] = await Promise.all([
        getWorkflow(numericId),
        listWorkflowVersions(numericId),
        listDataAssets(workspaceId),
      ])
      if (requestId !== loadSequence.current) return
      const latest = versionData[0] ?? null
      setWorkflow(workflowData)
      setVersion(latest)
      setVersions(versionData)
      setScheduleInput(workflowData.schedule)
      setRollbackTarget(versionData.find((item) => item.version < workflowData.current_version)?.version ?? null)
      setDatasets(assets.filter((asset) => asset.asset_type === 'dataset'))
      if (latest) populateVersion(latest)
    } catch (cause) {
      if (requestId !== loadSequence.current) return
      setWorkflow(null)
      setError(getErrorMessage(cause, '无法加载工作流'))
    } finally {
      if (requestId === loadSequence.current) setLoading(false)
    }
  }, [numericId, populateVersion, workspaceId])

  useEffect(() => {
    void Promise.resolve().then(load)
  }, [load])

  const buildDefinition = (): WorkflowDefinition | null => {
    if (!sql.trim() || !qualityAssetId) return null
    if (qualityRule !== 'row_count' && !column.trim()) return null
    if (qualityRule === 'row_count' && (!Number.isInteger(threshold) || threshold < 0)) return null
    if (qualityRule === 'freshness' && (!Number.isInteger(lookbackSeconds) || lookbackSeconds <= 0)) return null
    const config: QualityCheckNode['config'] = qualityRule === 'row_count'
      ? { rule: qualityRule, dataset_asset_id: qualityAssetId, threshold }
      : qualityRule === 'freshness'
        ? { rule: qualityRule, dataset_asset_id: qualityAssetId, column: column.trim(), lookback_seconds: lookbackSeconds }
        : { rule: qualityRule, dataset_asset_id: qualityAssetId, column: column.trim() }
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
          config,
          inputs: [qualityAssetId],
          outputs: [],
        },
      ],
      edges: [{ source: 'sql-1', target: 'quality-1' }],
    }
  }

  const publish = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (!canEdit) return
    const definition = buildDefinition()
    if (!definition) {
      setPublishError('请填写 SQL、质量检查数据集及当前规则所需字段。')
      return
    }
    setPublishing(true)
    setPublishError('')
    setRunError('')
    try {
      const published = await publishWorkflow(numericId, definition)
      setVersion(published)
      setVersions((current) => [published, ...current])
      setWorkflow((current) => current ? { ...current, current_version: published.version, status: 'published' } : current)
      setRollbackTarget(version?.version ?? null)
      setLastRun(null)
      onNotify(`工作流 v${published.version} 已发布`)
    } catch (cause) {
      setPublishError(getErrorMessage(cause, '发布工作流失败'))
    } finally {
      setPublishing(false)
    }
  }

  const run = async () => {
    if (!canEdit) return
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

  const updateSchedule = async (schedule: string) => {
    if (!canEdit || !schedule.trim()) return
    setScheduleSaving(true)
    setScheduleError('')
    try {
      const updated = await setWorkflowSchedule(numericId, schedule.trim())
      setWorkflow(updated)
      setScheduleInput(updated.schedule)
      onNotify(updated.schedule === 'manual' ? '调度已停用，工作流保留手动运行' : `调度已保存：${updated.schedule}`)
    } catch (cause) {
      setScheduleError(getErrorMessage(cause, '保存调度失败'))
    } finally {
      setScheduleSaving(false)
    }
  }

  const submitSchedule = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    void updateSchedule(scheduleInput)
  }

  const rollback = async () => {
    if (!rollbackTarget || !canEdit) return
    setRollingBack(true)
    setRollbackError('')
    try {
      const published = await rollbackWorkflow(numericId, rollbackTarget)
      setVersion(published)
      setVersions((current) => [published, ...current])
      setWorkflow((current) => current ? { ...current, current_version: published.version, status: 'published' } : current)
      populateVersion(published)
      onNotify(`已从 v${rollbackTarget} 创建新的已发布版本 v${published.version}`)
    } catch (cause) {
      setRollbackError(getErrorMessage(cause, '回滚工作流失败'))
    } finally {
      setRollingBack(false)
    }
  }

  if (workspaceLoading || loading) return <Card className="empty-state" role="status">正在加载工作流定义…</Card>
  if (error || !workflow) return <Card className="empty-state"><div className="inline-alert" role="alert">{error || '工作流不存在'}</div><Button icon="back" onClick={onBack}>返回工作流列表</Button></Card>

  const historicalVersions = versions.filter((item) => item.version < workflow.current_version)
  const columnLabel = qualityRule === 'not_null' ? '非空字段' : qualityRule === 'unique' ? '唯一字段' : '时间戳字段'

  return (
    <div className="page workflow-form-page">
      <div className="page-header">
        <div><button className="back-link" onClick={onBack}><Icon name="back" size={16} />返回工作流列表</button><div className="editor-name"><h1>{workflow.name}</h1><StatusBadge status={workflow.status === 'published' ? 'success' : workflow.status === 'paused' ? 'paused' : 'draft'} label={workflow.current_version > 0 ? `已发布 v${workflow.current_version}` : '未发布'} /></div><p>{workflow.description || workflow.workflow_key} · ID {workflow.id} · 环境 {workflow.environment}</p></div>
        <div className="page-actions"><Button icon="play" disabled={!canEdit || workflow.current_version === 0 || running} onClick={() => { void run() }}>{running ? '正在创建运行…' : '手动运行'}</Button></div>
      </div>
      {!canEdit && <p className="form-help">当前角色为只读；发布、运行、调度和回滚需要 Developer 或 Admin 角色。</p>}
      {runError && <div className="inline-alert" role="alert">{runError}</div>}
      {lastRun && <Card className="run-created-note" role="status">运行 #{lastRun.id} 已创建，后端返回状态为 <strong>{lastRun.status}</strong>。请在运行中心同步执行状态。</Card>}
      <div className="workflow-lifecycle-grid">
        <Card className="schedule-card">
          <div className="card-header"><div><h2>调度与手动停用</h2><p>{workflow.schedule === 'manual' ? '当前为手动运行，调度已停用。' : `当前调度：${workflow.schedule}`}</p></div><Tag>{workflow.schedule === 'manual' ? '手动' : '已调度'}</Tag></div>
          <form className="integration-form" onSubmit={submitSchedule}>
            <label>调度表达式<input aria-label="调度表达式" value={scheduleInput} onChange={(event) => setScheduleInput(event.target.value)} placeholder="0 0 6 * * ? *" required readOnly={!canEdit} /></label>
            {scheduleError && <div className="inline-alert" role="alert">{scheduleError}</div>}
            {canEdit && <div className="page-actions"><Button type="submit" disabled={scheduleSaving || workflow.current_version === 0 || !scheduleInput.trim()}>{scheduleSaving ? '正在保存…' : '保存调度'}</Button><Button type="button" disabled={scheduleSaving || workflow.current_version === 0 || workflow.schedule === 'manual'} onClick={() => { void updateSchedule('manual') }}>停用调度并改为手动</Button></div>}
          </form>
        </Card>
        <Card className="rollback-card">
          <div className="card-header"><div><h2>历史版本回滚</h2><p>从历史定义创建新的不可变版本，不修改旧版本。</p></div><Tag>{versions.length} 个版本</Tag></div>
          {historicalVersions.length === 0 ? <p className="muted-text">暂无可回滚的历史版本。</p> : <div className="rollback-controls"><label>目标版本<select aria-label="回滚目标版本" value={rollbackTarget ?? ''} onChange={(event) => setRollbackTarget(Number(event.target.value))}>{historicalVersions.map((item) => <option key={item.id} value={item.version}>v{item.version} · {new Date(item.published_at).toLocaleString('zh-CN')}</option>)}</select></label><Button disabled={!canEdit || !rollbackTarget || rollingBack} onClick={() => { void rollback() }}>{rollingBack ? '正在回滚…' : '回滚并创建新版本'}</Button></div>}
          {rollbackError && <div className="inline-alert" role="alert">{rollbackError}</div>}
        </Card>
      </div>
      <form onSubmit={publish}>
        <div className="workflow-form-flow">
          <Card className="node-form-card"><div className="card-header"><div><h2>1. Trino SQL</h2><p>sql-1 · trino_sql</p></div><Tag tone="blue">转换</Tag></div><div className="integration-form">
            <label>节点名称<input aria-label="SQL 节点名称" required value={sqlName} onChange={(event) => setSqlName(event.target.value)} /></label>
            <label>SQL 语句<textarea className="workflow-sql-input" aria-label="工作流 SQL" required value={sql} onChange={(event) => setSql(event.target.value)} /></label>
            <label>输出数据集（可选）<select aria-label="输出数据集" value={outputAssetId ?? ''} onChange={(event) => setOutputAssetId(event.target.value ? Number(event.target.value) : null)}><option value="">不指定输出资产</option>{datasets.map((asset) => <option key={asset.id} value={asset.id}>{asset.name}（ID {asset.id}）</option>)}</select></label>
          </div></Card>
          <div className="form-flow-connector" aria-label="SQL 完成后执行质量检查"><Icon name="chevron" /></div>
          <Card className="node-form-card"><div className="card-header"><div><h2>2. {qualityRuleLabels[qualityRule]}质量检查</h2><p>quality-1 · quality_check · {qualityRule}</p></div><Tag>质量</Tag></div><div className="integration-form">
            <label>节点名称<input aria-label="质量节点名称" required value={qualityName} onChange={(event) => setQualityName(event.target.value)} /></label>
            <label>质量规则<select aria-label="质量规则" value={qualityRule} onChange={(event) => setQualityRule(event.target.value as QualityRule)}><option value="not_null">非空（not_null）</option><option value="unique">唯一（unique）</option><option value="row_count">行数阈值（row_count）</option><option value="freshness">新鲜度（freshness）</option></select></label>
            <label>目标数据集<select aria-label="质量检查数据集" required value={qualityAssetId ?? ''} onChange={(event) => setQualityAssetId(event.target.value ? Number(event.target.value) : null)}><option value="">请选择数据集</option>{datasets.map((asset) => <option key={asset.id} value={asset.id}>{asset.name}（ID {asset.id}）</option>)}</select></label>
            {qualityRule !== 'row_count' && <label>{columnLabel}<input aria-label={columnLabel} required value={column} onChange={(event) => setColumn(event.target.value)} placeholder={qualityRule === 'freshness' ? '例如 updated_at' : '例如 id'} /></label>}
            {qualityRule === 'row_count' && <label>最小行数<input aria-label="最小行数" type="number" min={0} step={1} required value={threshold} onChange={(event) => setThreshold(Number(event.target.value))} /></label>}
            {qualityRule === 'freshness' && <label>新鲜度窗口（秒）<input aria-label="新鲜度窗口（秒）" type="number" min={1} step={1} required value={lookbackSeconds} onChange={(event) => setLookbackSeconds(Number(event.target.value))} /></label>}
            {datasets.length === 0 && <p className="form-help">当前工作空间没有数据集，请先在数据资产页创建。</p>}
          </div></Card>
        </div>
        {publishError && <div className="inline-alert" role="alert">{publishError}</div>}
        <Card className="publish-bar"><div><strong>发布新的不可变版本</strong><p>后端将校验两个节点及其依赖，并负责编译与执行映射；前端不预判执行结果。</p>{version?.external_workflow_code && <small>外部工作流编码：{version.external_workflow_code}</small>}</div><Button type="submit" variant="primary" icon="check" disabled={!canEdit || publishing || !qualityAssetId}>{publishing ? '正在发布…' : '发布工作流'}</Button></Card>
      </form>
    </div>
  )
}
