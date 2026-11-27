import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import {
  getErrorMessage,
  getRun,
  getRunDiagnosis,
  listRuns,
  listWorkflows,
  syncRun,
  type Run,
  type RunDiagnosis,
  type RunStatus,
  type Workflow,
} from '../api/client'
import { Icon } from '../components/Icon'
import { Button, Card, PageHeader, StatusBadge, Tag } from '../components/UI'
import { useWorkspace } from '../workspace/useWorkspace'

const statusPresentation: Record<RunStatus, { status: 'success' | 'running' | 'failed' | 'paused'; label: string }> = {
  queued: { status: 'running', label: '排队中' },
  running: { status: 'running', label: '运行中' },
  succeeded: { status: 'success', label: '成功' },
  failed: { status: 'failed', label: '失败' },
  cancelled: { status: 'paused', label: '已取消' },
}

function formatTime(value: string | null): string {
  return value ? new Date(value).toLocaleString('zh-CN') : '—'
}

export function Runs({ onNotify }: { onNotify: (message: string) => void }) {
  const { workspaceId, loading: workspaceLoading } = useWorkspace()
  const loadSequence = useRef(0)
  const [runs, setRuns] = useState<Run[]>([])
  const [workflows, setWorkflows] = useState<Workflow[]>([])
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [query, setQuery] = useState('')
  const [selectedId, setSelectedId] = useState<number | null>(null)
  const [detailLoading, setDetailLoading] = useState(false)
  const [detailError, setDetailError] = useState('')
  const [syncing, setSyncing] = useState(false)
  const [diagnosisLoading, setDiagnosisLoading] = useState(false)
  const [diagnosis, setDiagnosis] = useState<{ runId: number; data: RunDiagnosis } | null>(null)
  const [diagnosisError, setDiagnosisError] = useState<{ runId: number; message: string } | null>(null)

  const load = useCallback(async () => {
    await Promise.resolve()
    const requestId = ++loadSequence.current
    if (!workspaceId) {
      setRuns([])
      setWorkflows([])
      return
    }
    setLoading(true)
    setError('')
    try {
      const [runData, workflowData] = await Promise.all([listRuns(workspaceId), listWorkflows(workspaceId)])
      if (requestId !== loadSequence.current) return
      setRuns(runData)
      setWorkflows(workflowData)
    } catch (cause) {
      if (requestId !== loadSequence.current) return
      setRuns([])
      setWorkflows([])
      setError(getErrorMessage(cause, '无法加载运行实例'))
    } finally {
      if (requestId === loadSequence.current) setLoading(false)
    }
  }, [workspaceId])

  useEffect(() => {
    void Promise.resolve().then(load)
  }, [load])

  const workflowNames = useMemo(() => new Map(workflows.map((workflow) => [workflow.id, workflow.name])), [workflows])
  const filtered = useMemo(() => runs.filter((run) => (
    `${run.id}${workflowNames.get(run.workflow_id) ?? run.workflow_id}`.toLowerCase().includes(query.toLowerCase())
  )), [query, runs, workflowNames])
  const selected = runs.find((run) => run.id === selectedId) ?? filtered[0] ?? null

  const updateRun = (updated: Run) => {
    setRuns((current) => current.map((run) => run.id === updated.id ? updated : run))
  }

  const openDetail = async (runId: number) => {
    setSelectedId(runId)
    setDetailLoading(true)
    setDetailError('')
    try {
      updateRun(await getRun(runId))
    } catch (cause) {
      setDetailError(getErrorMessage(cause, '无法加载运行详情'))
    } finally {
      setDetailLoading(false)
    }
  }

  const sync = async () => {
    if (!selected) return
    setSyncing(true)
    setDetailError('')
    try {
      const updated = await syncRun(selected.id)
      updateRun(updated)
      onNotify(`运行 #${updated.id} 已同步，状态：${updated.status}`)
    } catch (cause) {
      setDetailError(getErrorMessage(cause, '同步运行状态失败'))
    } finally {
      setSyncing(false)
    }
  }

  const diagnose = async () => {
    if (!selected) return
    setDiagnosisLoading(true)
    setDiagnosisError(null)
    try {
      const data = await getRunDiagnosis(selected.id)
      setDiagnosis({ runId: selected.id, data })
    } catch (cause) {
      setDiagnosis(null)
      setDiagnosisError({ runId: selected.id, message: getErrorMessage(cause, '无法加载规则诊断') })
    } finally {
      setDiagnosisLoading(false)
    }
  }

  return (
    <div className="page runs-page">
      <PageHeader eyebrow="日常工作" title="运行中心" description="查看真实运行状态，手动同步执行引擎状态并读取规则诊断。" actions={<Button icon="refresh" onClick={() => { void load() }} disabled={!workspaceId || loading}>刷新列表</Button>} />
      {workspaceLoading || loading ? <Card className="empty-state" role="status">正在加载运行实例…</Card> : error ? <Card className="inline-alert" role="alert">{error}<Button size="small" onClick={() => { void load() }}>重试</Button></Card> : !workspaceId ? <Card className="empty-state">请先选择可用工作空间。</Card> : <>
        <Card className="list-card run-list-card">
          <div className="list-toolbar"><label className="table-search"><Icon name="search" size={17} /><input aria-label="搜索运行实例" value={query} onChange={(event) => setQuery(event.target.value)} placeholder="搜索实例 ID 或工作流" /></label><span className="muted-text">共 {filtered.length} 条</span></div>
          {filtered.length === 0 ? <div className="empty-state"><Icon name="runs" size={28} /><strong>{runs.length === 0 ? '当前工作空间还没有运行实例' : '没有匹配的运行实例'}</strong><p>{runs.length === 0 ? '发布工作流并创建手动运行后，实例会显示在这里。' : '请调整搜索词。'}</p></div> : <div className="table-wrap"><table className="data-table"><thead><tr><th>实例 / 工作流</th><th>状态</th><th>创建时间</th><th>开始时间</th><th>结束时间</th><th>触发方式</th><th>尝试次数</th></tr></thead><tbody>
            {filtered.map((run) => {
              const status = statusPresentation[run.status]
              return <tr key={run.id} className={`clickable-row ${selected?.id === run.id ? 'selected-row' : ''}`} onClick={() => { void openDetail(run.id) }}><td><div className="run-name-cell"><strong>{workflowNames.get(run.workflow_id) ?? `工作流 #${run.workflow_id}`}</strong><small>运行 #{run.id} · 版本记录 #{run.workflow_version_id}</small></div></td><td><StatusBadge status={status.status} label={status.label} /></td><td>{formatTime(run.created_at)}</td><td>{formatTime(run.started_at)}</td><td>{formatTime(run.finished_at)}</td><td>{run.trigger_type}</td><td>{run.attempt}</td></tr>
            })}
          </tbody></table></div>}
        </Card>
        {selected && <Card className="run-detail-card"><div className="run-detail-header"><div><div className="run-detail-title"><h2>{workflowNames.get(selected.workflow_id) ?? `工作流 #${selected.workflow_id}`}</h2><StatusBadge status={statusPresentation[selected.status].status} label={statusPresentation[selected.status].label} /></div><p>运行 #{selected.id} · 工作流 #{selected.workflow_id} · 外部实例 {selected.external_run_id ?? '尚未分配'}</p></div><div className="page-actions"><Button icon="refresh" onClick={() => { void openDetail(selected.id) }}>读取详情</Button><Button variant="primary" icon="refresh" disabled={syncing} onClick={() => { void sync() }}>{syncing ? '正在同步…' : '同步状态'}</Button></div></div>
          {detailLoading ? <div className="empty-state" role="status">正在读取运行详情…</div> : <div className="run-detail-content">
            {detailError && <div className="inline-alert" role="alert">{detailError}</div>}
            <dl className="detail-grid"><div><dt>状态</dt><dd>{selected.status}</dd></div><div><dt>创建时间</dt><dd>{formatTime(selected.created_at)}</dd></div><div><dt>开始时间</dt><dd>{formatTime(selected.started_at)}</dd></div><div><dt>结束时间</dt><dd>{formatTime(selected.finished_at)}</dd></div><div><dt>触发方式</dt><dd>{selected.trigger_type}</dd></div><div><dt>尝试次数</dt><dd>{selected.attempt}</dd></div></dl>
            {selected.error_summary && <div className="execution-error"><strong>后端错误摘要</strong><p>{selected.error_summary}</p></div>}
            <div className="diagnosis-actions"><Button icon="sparkles" onClick={() => { void diagnose() }} disabled={diagnosisLoading}>{diagnosisLoading ? '正在读取诊断…' : '查看规则诊断'}</Button><span>只读规则诊断，不调用模型，不执行修复。</span></div>
            {diagnosisError?.runId === selected.id && <div className="inline-alert" role="alert">{diagnosisError.message}</div>}
            {diagnosis?.runId === selected.id && <section className="rule-diagnosis" aria-label="规则诊断结果"><div className="diagnosis-heading"><div><span><Icon name="sparkles" size={18} /></span><strong>规则诊断</strong><Tag tone="purple">{diagnosis.data.source}</Tag></div><Tag>{diagnosis.data.category}</Tag></div><div className="diagnosis-summary"><span>失败摘要</span><p>{diagnosis.data.summary}</p></div><div className="diagnosis-columns"><div><h3>证据</h3>{diagnosis.data.evidence.length === 0 ? <p>暂无证据</p> : <ul>{diagnosis.data.evidence.map((item) => <li key={item}>{item}</li>)}</ul>}</div><div><h3>建议</h3>{diagnosis.data.suggestions.length === 0 ? <p>暂无建议</p> : <ol>{diagnosis.data.suggestions.map((item) => <li key={item}>{item}</li>)}</ol>}</div></div></section>}
          </div>}
        </Card>}
      </>}
    </div>
  )
}
