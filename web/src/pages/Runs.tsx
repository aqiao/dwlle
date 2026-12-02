import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import {
  getErrorMessage,
  getRun,
  getRunDiagnosis,
  getRunLogs,
  listRunQualityResults,
  listRuns,
  listWorkflows,
  retryRun,
  syncRun,
  updateRunDiagnosisFeedback,
  type QualityResult,
  type Run,
  type RunDiagnosis,
  type RunLogs,
  type RunStatus,
  type Workflow,
} from '../api/client'
import { hasWorkspaceRole } from '../auth/roles'
import { useAuth } from '../auth/useAuth'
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

const qualityRuleLabels = {
  not_null: '非空',
  unique: '唯一',
  row_count: '行数阈值',
  freshness: '新鲜度',
}

function formatTime(value: string | null): string {
  return value ? new Date(value).toLocaleString('zh-CN') : '—'
}

export function Runs({ onNotify }: { onNotify: (message: string) => void }) {
  const { workspaceId, currentWorkspace, loading: workspaceLoading } = useWorkspace()
  const { user } = useAuth()
  const canEdit = hasWorkspaceRole(user, currentWorkspace, 'Developer')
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
  const [retrying, setRetrying] = useState(false)
  const [diagnosisLoading, setDiagnosisLoading] = useState(false)
  const [diagnosis, setDiagnosis] = useState<{ runId: number; data: RunDiagnosis } | null>(null)
  const [diagnosisError, setDiagnosisError] = useState<{ runId: number; message: string } | null>(null)
  const [feedbackLoading, setFeedbackLoading] = useState<boolean | null>(null)
  const [feedbackError, setFeedbackError] = useState('')
  const [logsLoading, setLogsLoading] = useState(false)
  const [logLimit, setLogLimit] = useState(100)
  const [logs, setLogs] = useState<{ runId: number; data: RunLogs } | null>(null)
  const [logsError, setLogsError] = useState<{ runId: number; message: string } | null>(null)
  const [qualityLoading, setQualityLoading] = useState(false)
  const [qualityResults, setQualityResults] = useState<{ runId: number; data: QualityResult[] } | null>(null)
  const [qualityError, setQualityError] = useState<{ runId: number; message: string } | null>(null)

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
    if (!selected || !canEdit) return
    setSyncing(true)
    setDetailError('')
    try {
      const updated = await syncRun(selected.id)
      updateRun(updated)
      setQualityResults(null)
      onNotify(`运行 #${updated.id} 已同步，状态：${updated.status}`)
    } catch (cause) {
      setDetailError(getErrorMessage(cause, '同步运行状态失败'))
    } finally {
      setSyncing(false)
    }
  }

  const retry = async () => {
    if (!selected || !canEdit) return
    setRetrying(true)
    setDetailError('')
    try {
      const created = await retryRun(selected.id)
      setRuns((current) => [created, ...current])
      setSelectedId(created.id)
      setDiagnosis(null)
      setLogs(null)
      setQualityResults(null)
      onNotify(`重试运行 #${created.id} 已创建，attempt=${created.attempt}，状态：${created.status}`)
    } catch (cause) {
      setDetailError(getErrorMessage(cause, '重试运行失败'))
    } finally {
      setRetrying(false)
    }
  }

  const loadLogs = async () => {
    if (!selected) return
    const runId = selected.id
    setLogsLoading(true)
    setLogsError(null)
    try {
      const data = await getRunLogs(runId, logLimit)
      setLogs({ runId, data })
    } catch (cause) {
      setLogs(null)
      setLogsError({ runId, message: getErrorMessage(cause, '无法读取受控运行日志') })
    } finally {
      setLogsLoading(false)
    }
  }

  const loadQualityResults = async () => {
    if (!selected) return
    const runId = selected.id
    setQualityLoading(true)
    setQualityError(null)
    try {
      const data = await listRunQualityResults(runId)
      setQualityResults({ runId, data })
    } catch (cause) {
      setQualityResults(null)
      setQualityError({ runId, message: getErrorMessage(cause, '无法读取质量结果') })
    } finally {
      setQualityLoading(false)
    }
  }

  const diagnose = async () => {
    if (!selected) return
    setDiagnosisLoading(true)
    setDiagnosisError(null)
    setFeedbackError('')
    try {
      const data = await getRunDiagnosis(selected.id)
      setDiagnosis({ runId: selected.id, data })
    } catch (cause) {
      setDiagnosis(null)
      setDiagnosisError({ runId: selected.id, message: getErrorMessage(cause, '无法加载失败诊断') })
    } finally {
      setDiagnosisLoading(false)
    }
  }

  const submitFeedback = async (helpful: boolean) => {
    if (!selected || diagnosis?.runId !== selected.id) return
    setFeedbackLoading(helpful)
    setFeedbackError('')
    try {
      const feedback = await updateRunDiagnosisFeedback(selected.id, helpful)
      setDiagnosis((current) => current?.runId === selected.id ? { ...current, data: { ...current.data, feedback } } : current)
      onNotify(`已保存诊断反馈：${helpful ? '有帮助' : '无帮助'}`)
    } catch (cause) {
      setFeedbackError(getErrorMessage(cause, '保存诊断反馈失败'))
    } finally {
      setFeedbackLoading(null)
    }
  }

  return (
    <div className="page runs-page">
      <PageHeader eyebrow="日常工作" title="运行中心" description="查看真实运行状态、脱敏日志、质量结果与只读失败诊断，并按原版本创建重试运行。" actions={<Button icon="refresh" onClick={() => { void load() }} disabled={!workspaceId || loading}>刷新列表</Button>} />
      {!canEdit && workspaceId && <p className="form-help">当前角色可读取运行、日志、质量结果和诊断并提交反馈；同步与重试需要 Developer 或 Admin 角色。</p>}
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
        {selected && <Card className="run-detail-card"><div className="run-detail-header"><div><div className="run-detail-title"><h2>{workflowNames.get(selected.workflow_id) ?? `工作流 #${selected.workflow_id}`}</h2><StatusBadge status={statusPresentation[selected.status].status} label={statusPresentation[selected.status].label} /></div><p>运行 #{selected.id} · 工作流 #{selected.workflow_id} · 外部实例 {selected.external_run_id ?? '尚未分配'}</p></div><div className="page-actions"><Button icon="refresh" onClick={() => { void openDetail(selected.id) }}>读取详情</Button><Button icon="refresh" disabled={!canEdit || syncing} onClick={() => { void sync() }}>{syncing ? '正在同步…' : '同步状态'}</Button>{(selected.status === 'failed' || selected.status === 'cancelled') && <Button variant="primary" icon="play" disabled={!canEdit || retrying} onClick={() => { void retry() }}>{retrying ? '正在重试…' : '按原版本重试'}</Button>}</div></div>
          {detailLoading ? <div className="empty-state" role="status">正在读取运行详情…</div> : <div className="run-detail-content">
            {detailError && <div className="inline-alert" role="alert">{detailError}</div>}
            <dl className="detail-grid"><div><dt>状态</dt><dd>{selected.status}</dd></div><div><dt>创建时间</dt><dd>{formatTime(selected.created_at)}</dd></div><div><dt>开始时间</dt><dd>{formatTime(selected.started_at)}</dd></div><div><dt>结束时间</dt><dd>{formatTime(selected.finished_at)}</dd></div><div><dt>触发方式</dt><dd>{selected.trigger_type}</dd></div><div><dt>尝试次数</dt><dd>{selected.attempt}</dd></div></dl>
            {selected.error_summary && <div className="execution-error"><strong>后端错误摘要</strong><p>{selected.error_summary}</p></div>}
            <section className="run-evidence-section" aria-label="运行日志与质量结果">
              <div className="run-evidence-actions">
                <div><h3>受控任务日志</h3><p>日志由 dwlle-api 脱敏并限制条数，浏览器不直接访问执行引擎。</p></div>
                <label>日志条数<input aria-label="日志条数" type="number" min={1} max={100} value={logLimit} onChange={(event) => setLogLimit(Number(event.target.value))} /></label>
                <Button disabled={logsLoading || !Number.isInteger(logLimit) || logLimit < 1 || logLimit > 100} onClick={() => { void loadLogs() }}>{logsLoading ? '正在读取日志…' : '读取脱敏日志'}</Button>
                <Button disabled={qualityLoading} onClick={() => { void loadQualityResults() }}>{qualityLoading ? '正在读取质量结果…' : '读取质量结果'}</Button>
              </div>
              {logsError?.runId === selected.id && <div className="inline-alert" role="alert">{logsError.message}</div>}
              {qualityError?.runId === selected.id && <div className="inline-alert" role="alert">{qualityError.message}</div>}
              {logs?.runId === selected.id && <div className="run-log-list">{logs.data.entries.length === 0 ? <p className="muted-text">后端未返回任务日志。</p> : logs.data.entries.map((entry) => <article key={entry.task_instance_id} className="run-log-entry"><div><strong>{entry.task_name}</strong><Tag>{entry.state}</Tag><code>task #{entry.task_instance_id}</code></div><small>{formatTime(entry.started_at)} ～ {formatTime(entry.finished_at)}</small><pre>{entry.message || '（空日志）'}</pre></article>)}</div>}
              {qualityResults?.runId === selected.id && <div className="quality-result-list"><h3>质量结果</h3>{qualityResults.data.length === 0 ? <p className="muted-text">后端未返回质量结果；可在同步执行状态后重试。</p> : <div className="table-wrap"><table className="data-table"><thead><tr><th>节点 / 规则</th><th>Dataset</th><th>状态</th><th>违规数</th><th>观测值</th><th>错误摘要</th></tr></thead><tbody>{qualityResults.data.map((result) => <tr key={result.id}><td><strong>{result.node_id}</strong><small>{qualityRuleLabels[result.rule]} · {result.rule}</small></td><td>#{result.dataset_asset_id}</td><td><StatusBadge status={result.status === 'passed' ? 'success' : 'failed'} label={result.status} /></td><td>{result.violation_count ?? '—'}</td><td>{result.observed_value ?? '—'}</td><td>{result.error_summary || '—'}</td></tr>)}</tbody></table></div>}</div>}
            </section>
            <div className="diagnosis-actions"><Button icon="sparkles" onClick={() => { void diagnose() }} disabled={diagnosisLoading}>{diagnosisLoading ? '正在读取诊断…' : '查看诊断'}</Button><span>仅失败运行可诊断；规则或模型结果均为只读，不执行修复。</span></div>
            {diagnosisError?.runId === selected.id && <div className="inline-alert" role="alert">{diagnosisError.message}</div>}
            {diagnosis?.runId === selected.id && <section className="rule-diagnosis" aria-label="失败诊断结果"><div className="diagnosis-heading"><div><span><Icon name="sparkles" size={18} /></span><strong>{diagnosis.data.source === 'model' ? '模型辅助诊断' : '规则诊断'}</strong><Tag tone="purple">{diagnosis.data.source}</Tag>{diagnosis.data.model_provider && <Tag>{diagnosis.data.model_provider}</Tag>}</div><Tag>{diagnosis.data.category}</Tag></div><div className="diagnosis-summary"><span>失败摘要</span><p>{diagnosis.data.summary}</p></div>
              <div className="root-cause-list"><h3>根因候选</h3>{(diagnosis.data.root_cause_candidates ?? []).length === 0 ? <p>后端未返回根因候选。</p> : <ol>{diagnosis.data.root_cause_candidates.map((candidate, index) => <li key={`${candidate.cause}-${index}`}><p>{candidate.cause}</p><div>{candidate.evidence_references.map((reference) => <a key={reference} href={`#diagnosis-evidence-${selected.id}-${reference}`}><code>{reference}</code></a>)}</div></li>)}</ol>}</div>
              <div className="diagnosis-evidence-list"><h3>证据引用</h3>{(diagnosis.data.evidence_references ?? []).length === 0 ? diagnosis.data.evidence.length === 0 ? <p>暂无证据</p> : diagnosis.data.evidence.map((item, index) => <div key={`${item}-${index}`}><p>{item}</p></div>) : diagnosis.data.evidence_references.map((reference, index) => <div key={reference} id={`diagnosis-evidence-${selected.id}-${reference}`}><code>{reference}</code><p>{diagnosis.data.evidence[index] ?? '后端未返回该引用的证据内容。'}</p></div>)}</div>
              <div className="diagnosis-suggestions"><h3>修复建议</h3>{diagnosis.data.suggestions.length === 0 ? <p>暂无建议</p> : <ol>{diagnosis.data.suggestions.map((item) => <li key={item}>{item}</li>)}</ol>}</div>
              <div className="diagnosis-feedback"><span>诊断是否有帮助？{diagnosis.data.feedback && <strong>已标记为{diagnosis.data.feedback.helpful ? '有帮助' : '无帮助'}</strong>}</span><div><Button size="small" aria-pressed={diagnosis.data.feedback?.helpful === true} disabled={feedbackLoading !== null} onClick={() => { void submitFeedback(true) }}>{feedbackLoading === true ? '正在保存…' : '有帮助'}</Button><Button size="small" aria-pressed={diagnosis.data.feedback?.helpful === false} disabled={feedbackLoading !== null} onClick={() => { void submitFeedback(false) }}>{feedbackLoading === false ? '正在保存…' : '无帮助'}</Button></div></div>
              {feedbackError && <div className="inline-alert" role="alert">{feedbackError}</div>}
            </section>}
          </div>}
        </Card>}
      </>}
    </div>
  )
}
