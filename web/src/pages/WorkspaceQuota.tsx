import { useCallback, useEffect, useRef, useState, type FormEvent } from 'react'
import {
  getErrorMessage,
  getWorkspaceQuota,
  updateWorkspaceQuota,
  type WorkspaceQuota as WorkspaceQuotaValue,
} from '../api/client'
import { getWorkspaceRole } from '../auth/roles'
import { useAuth } from '../auth/useAuth'
import { Button, Card, Tag } from '../components/UI'
import { useWorkspace } from '../workspace/useWorkspace'

export function WorkspaceQuota({ onNotify }: { onNotify: (message: string) => void }) {
  const { workspaceId, currentWorkspace } = useWorkspace()
  const { user } = useAuth()
  const role = getWorkspaceRole(user, currentWorkspace)
  const isAdmin = role === 'Admin'
  const loadSequence = useRef(0)
  const [quota, setQuota] = useState<WorkspaceQuotaValue | null>(null)
  const [loading, setLoading] = useState(false)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')

  const load = useCallback(async () => {
    await Promise.resolve()
    const requestId = ++loadSequence.current
    if (!workspaceId) {
      setQuota(null)
      return
    }
    setLoading(true)
    setError('')
    try {
      const data = await getWorkspaceQuota(workspaceId)
      if (requestId === loadSequence.current) setQuota(data)
    } catch (cause) {
      if (requestId !== loadSequence.current) return
      setQuota(null)
      setError(getErrorMessage(cause, '无法读取工作空间配额'))
    } finally {
      if (requestId === loadSequence.current) setLoading(false)
    }
  }, [workspaceId])

  useEffect(() => {
    void Promise.resolve().then(load)
  }, [load])

  const update = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (!workspaceId || !quota || !isAdmin) return
    setSaving(true)
    setError('')
    try {
      const updated = await updateWorkspaceQuota(workspaceId, {
        max_concurrent_runs: quota.max_concurrent_runs,
        query_timeout_seconds: quota.query_timeout_seconds,
        max_result_rows: quota.max_result_rows,
        max_scan_bytes: quota.max_scan_bytes,
      })
      setQuota(updated)
      onNotify(`工作空间配额已保存：最大并发运行 ${updated.max_concurrent_runs}`)
    } catch (cause) {
      setError(getErrorMessage(cause, '保存工作空间配额失败'))
    } finally {
      setSaving(false)
    }
  }

  const setField = (field: keyof Omit<WorkspaceQuotaValue, 'workspace_id'>, value: number) => {
    setQuota((current) => current ? { ...current, [field]: value } : current)
  }

  return (
    <Card className="workspace-quota-card">
      <div className="card-header"><div><h2>Workspace 资源配额</h2><p>配额由后端统一执行；扫描字节限制依赖 Trino 可用统计，可能是执行后检查，不代表精确的事前阻断。</p></div><Tag tone={isAdmin ? 'blue' : 'default'}>{role ? `${role} · ${isAdmin ? '可编辑' : '只读'}` : '无工作空间角色'}</Tag></div>
      {loading ? <div className="empty-state" role="status">正在读取工作空间配额…</div> : !workspaceId ? <p className="muted-text">请先选择工作空间。</p> : error && !quota ? <div className="inline-alert" role="alert">{error}<Button size="small" onClick={() => { void load() }}>重试</Button></div> : quota && <form className="integration-form" onSubmit={update}>
        <div className="quota-form-grid">
          <label>最大并发运行数<input aria-label="最大并发运行数" type="number" min={1} max={1000} required value={quota.max_concurrent_runs} readOnly={!isAdmin} onChange={(event) => setField('max_concurrent_runs', Number(event.target.value))} /></label>
          <label>查询超时（秒）<input aria-label="查询超时（秒）" type="number" min={1} max={300} required value={quota.query_timeout_seconds} readOnly={!isAdmin} onChange={(event) => setField('query_timeout_seconds', Number(event.target.value))} /></label>
          <label>最大返回行数<input aria-label="最大返回行数" type="number" min={1} max={1000} required value={quota.max_result_rows} readOnly={!isAdmin} onChange={(event) => setField('max_result_rows', Number(event.target.value))} /></label>
          <label>最大扫描字节数<input aria-label="最大扫描字节数" type="number" min={1} max={1024 ** 5} required value={quota.max_scan_bytes} readOnly={!isAdmin} onChange={(event) => setField('max_scan_bytes', Number(event.target.value))} /></label>
        </div>
        {error && <div className="inline-alert" role="alert">{error}</div>}
        <div className="quota-form-footer"><span>{isAdmin ? '保存后立即以后端返回值为准。' : '仅 Admin 可修改配额；当前角色只能读取。'}</span><div className="page-actions"><Button icon="refresh" type="button" disabled={loading || saving} onClick={() => { void load() }}>重新读取</Button>{isAdmin && <Button variant="primary" type="submit" disabled={saving}>{saving ? '正在保存…' : '保存配额'}</Button>}</div></div>
      </form>}
    </Card>
  )
}
