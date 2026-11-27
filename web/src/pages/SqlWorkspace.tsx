import { useCallback, useEffect, useRef, useState, type FormEvent } from 'react'
import { executeQuery, getErrorMessage, listQueries, type QueryResult } from '../api/client'
import { Icon } from '../components/Icon'
import { Button, Card, PageHeader, StatusBadge, Tag } from '../components/UI'
import { useWorkspace } from '../workspace/useWorkspace'

function cellText(value: unknown): string {
  if (value === null || value === undefined) return 'NULL'
  if (typeof value === 'object') return JSON.stringify(value)
  return String(value)
}

export function SqlWorkspace({ onNotify }: { onNotify: (message: string) => void }) {
  const { workspaceId, currentWorkspace, environment, loading: workspaceLoading } = useWorkspace()
  const historySequence = useRef(0)
  const [sql, setSql] = useState('SELECT 1 AS id')
  const [maxRows, setMaxRows] = useState(100)
  const [executing, setExecuting] = useState(false)
  const [executionError, setExecutionError] = useState('')
  const [result, setResult] = useState<QueryResult | null>(null)
  const [history, setHistory] = useState<QueryResult[]>([])
  const [historyLoading, setHistoryLoading] = useState(false)
  const [historyError, setHistoryError] = useState('')
  const [tab, setTab] = useState<'result' | 'history'>('result')

  const loadHistory = useCallback(async () => {
    await Promise.resolve()
    const requestId = ++historySequence.current
    if (!workspaceId) {
      setHistory([])
      return
    }
    setHistoryLoading(true)
    setHistoryError('')
    try {
      const data = await listQueries(workspaceId)
      if (requestId === historySequence.current) setHistory(data)
    } catch (cause) {
      if (requestId !== historySequence.current) return
      setHistory([])
      setHistoryError(getErrorMessage(cause, '无法加载查询历史'))
    } finally {
      if (requestId === historySequence.current) setHistoryLoading(false)
    }
  }, [workspaceId])

  useEffect(() => {
    void Promise.resolve().then(loadHistory)
  }, [loadHistory])

  const execute = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (!workspaceId || !sql.trim()) {
      setExecutionError('请输入一条 SELECT 或 WITH 查询。')
      return
    }
    setExecuting(true)
    setExecutionError('')
    setResult(null)
    setTab('result')
    try {
      const queryResult = await executeQuery({ workspace_id: workspaceId, environment, sql: sql.trim(), max_rows: maxRows })
      setResult(queryResult)
      if (queryResult.status === 'succeeded') onNotify(`查询 ${queryResult.query_id} 已完成，返回 ${queryResult.row_count} 行`)
      await loadHistory()
    } catch (cause) {
      setExecutionError(getErrorMessage(cause, '查询执行失败'))
    } finally {
      setExecuting(false)
    }
  }

  return (
    <div className="page sql-integration-page">
      <PageHeader eyebrow="日常工作" title="SQL 工作台" description="通过 dwlle 公共查询 API 执行单条 Trino SELECT/WITH，并展示真实返回结果。" />
      {!workspaceId && !workspaceLoading ? <Card className="empty-state">请先选择可用工作空间。</Card> : <>
        <Card className="query-editor-card"><form onSubmit={execute}>
          <div className="query-context"><div><Tag tone="blue">{currentWorkspace?.name ?? '正在加载工作空间'}</Tag><Tag>{environment}</Tag><span>仅 SELECT / WITH · 服务端超时与行数限制</span></div><label>最大返回行数<input aria-label="最大返回行数" type="number" min={1} max={1000} value={maxRows} onChange={(event) => setMaxRows(Number(event.target.value))} /></label></div>
          <div className="code-editor integration-code-editor"><div className="line-numbers">{sql.split('\n').map((_, index) => <span key={index}>{index + 1}</span>)}</div><textarea aria-label="SQL 编辑器" spellCheck={false} value={sql} onChange={(event) => setSql(event.target.value)} placeholder="SELECT 1 AS id" /></div>
          {executionError && <div className="inline-alert" role="alert">{executionError}</div>}
          <div className="query-actions"><span>写操作、多语句和引擎异常由后端明确拒绝或返回，不生成模拟结果。</span><Button type="submit" variant="primary" icon="play" disabled={!workspaceId || executing}>{executing ? '正在执行…' : '运行查询'}</Button></div>
        </form></Card>
        <Card className="query-result-card">
          <div className="result-tabs"><button className={tab === 'result' ? 'active' : ''} onClick={() => setTab('result')}>查询结果{result && <Tag>{result.row_count} 行</Tag>}</button><button className={tab === 'history' ? 'active' : ''} onClick={() => setTab('history')}>执行历史</button><div>{result && <StatusBadge status={result.status === 'succeeded' ? 'success' : result.status === 'failed' ? 'failed' : 'running'} label={result.status} />}<button className="icon-button" aria-label="刷新查询历史" onClick={() => { void loadHistory() }}><Icon name="refresh" size={16} /></button></div></div>
          {tab === 'history' ? historyLoading ? <div className="empty-state" role="status">正在加载查询历史…</div> : historyError ? <div className="inline-alert" role="alert">{historyError}<Button size="small" onClick={() => { void loadHistory() }}>重试</Button></div> : history.length === 0 ? <div className="empty-state"><Icon name="clock" size={28} /><strong>当前工作空间还没有查询历史</strong></div> : <div className="table-wrap"><table className="data-table"><thead><tr><th>查询 ID</th><th>状态</th><th>返回行数</th><th>耗时</th><th>错误摘要</th></tr></thead><tbody>{history.map((item) => <tr key={item.query_id}><td><code>{item.query_id}</code></td><td>{item.status}</td><td>{item.row_count}</td><td>{item.elapsed_ms} ms</td><td>{item.error_summary || '—'}</td></tr>)}</tbody></table></div> : executing ? <div className="empty-state" role="status">正在等待后端查询结果…</div> : !result ? <div className="empty-state"><Icon name="sql" size={28} /><strong>尚未执行查询</strong><p>运行后，这里会显示后端返回的列、行和状态。</p></div> : <>
            <div className="query-result-meta"><span>查询 ID：<code>{result.query_id}</code></span><span>返回 {result.row_count} 行</span><span>{result.elapsed_ms} ms</span></div>
            {result.status === 'failed' ? <div className="execution-error" role="alert"><strong>查询失败</strong><p>{result.error_summary || '后端未提供错误摘要。'}</p></div> : result.status !== 'succeeded' ? <div className="empty-state">查询当前状态：{result.status}</div> : result.rows.length === 0 ? <div className="empty-state"><Icon name="check" size={28} /><strong>查询成功，返回 0 行</strong></div> : <div className="table-wrap result-table-wrap"><table className="data-table result-table"><thead><tr>{result.columns.map((column) => <th key={column.name}>{column.name}<small>{column.type}</small></th>)}</tr></thead><tbody>{result.rows.map((row, rowIndex) => <tr key={rowIndex}>{row.map((value, columnIndex) => <td key={`${rowIndex}-${columnIndex}`}>{cellText(value)}</td>)}</tr>)}</tbody></table></div>}
          </>}
        </Card>
      </>}
    </div>
  )
}
