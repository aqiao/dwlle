import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent } from 'react'
import { createRun, createWorkflow, getErrorMessage, listWorkflows, type Workflow } from '../api/client'
import { hasWorkspaceRole } from '../auth/roles'
import { useAuth } from '../auth/useAuth'
import { Icon } from '../components/Icon'
import { Button, Card, PageHeader, StatusBadge, Tag } from '../components/UI'
import { useWorkspace } from '../workspace/useWorkspace'

interface WorkflowsProps {
  onOpen: (id: number) => void
  onNotify: (message: string) => void
}

const workflowStatus = {
  draft: { status: 'draft' as const, label: '草稿' },
  published: { status: 'success' as const, label: '已发布' },
  paused: { status: 'paused' as const, label: '已暂停' },
}

export function Workflows({ onOpen, onNotify }: WorkflowsProps) {
  const { workspaceId, currentWorkspace, environment, loading: workspaceLoading } = useWorkspace()
  const { user } = useAuth()
  const canEdit = hasWorkspaceRole(user, currentWorkspace, 'Developer')
  const loadSequence = useRef(0)
  const [items, setItems] = useState<Workflow[]>([])
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [query, setQuery] = useState('')
  const [showCreate, setShowCreate] = useState(false)
  const [creating, setCreating] = useState(false)
  const [createError, setCreateError] = useState('')
  const [runningId, setRunningId] = useState<number | null>(null)
  const [actionError, setActionError] = useState('')

  const load = useCallback(async () => {
    await Promise.resolve()
    const requestId = ++loadSequence.current
    if (!workspaceId) {
      setItems([])
      return
    }
    setLoading(true)
    setError('')
    try {
      const data = await listWorkflows(workspaceId)
      if (requestId === loadSequence.current) setItems(data)
    } catch (cause) {
      if (requestId !== loadSequence.current) return
      setItems([])
      setError(getErrorMessage(cause, '无法加载工作流'))
    } finally {
      if (requestId === loadSequence.current) setLoading(false)
    }
  }, [workspaceId])

  useEffect(() => {
    void Promise.resolve().then(load)
  }, [load])

  const filtered = useMemo(() => items.filter((workflow) => (
    `${workflow.name}${workflow.description}${workflow.owner}`.toLowerCase().includes(query.toLowerCase())
  )), [items, query])

  const create = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (!workspaceId || !canEdit) return
    const form = new FormData(event.currentTarget)
    setCreating(true)
    setCreateError('')
    try {
      const workflow = await createWorkflow({
        workspace_id: workspaceId,
        scenario_id: null,
        workflow_key: String(form.get('workflow_key') ?? '').trim(),
        name: String(form.get('name') ?? '').trim(),
        description: String(form.get('description') ?? '').trim(),
        schedule: 'manual',
        owner: String(form.get('owner') ?? '').trim(),
        environment,
      })
      onNotify(`工作流「${workflow.name}」已创建，请编辑并发布`)
      onOpen(workflow.id)
    } catch (cause) {
      setCreateError(getErrorMessage(cause, '创建工作流失败'))
    } finally {
      setCreating(false)
    }
  }

  const run = async (workflow: Workflow) => {
    if (!canEdit) return
    setRunningId(workflow.id)
    setActionError('')
    try {
      const created = await createRun(workflow.id)
      onNotify(`运行 #${created.id} 已创建，当前状态：${created.status}`)
    } catch (cause) {
      setActionError(getErrorMessage(cause, '创建运行失败'))
    } finally {
      setRunningId(null)
    }
  }

  return (
    <div className="page workflows-page">
      <PageHeader
        eyebrow="日常工作"
        title="工作流"
        description="在当前工作空间创建、编辑、发布并手动运行 Trino SQL 与质量检查工作流。"
        actions={<><Button icon="refresh" onClick={() => { void load() }} disabled={!workspaceId || loading}>刷新</Button><Button variant="primary" icon="plus" onClick={() => { setShowCreate(!showCreate); setCreateError('') }} disabled={!workspaceId || !canEdit}>新建工作流</Button></>}
      />
      {showCreate && <Card className="integration-form-card"><form className="integration-form" onSubmit={create}>
        <div className="section-heading"><div><h2>创建工作流</h2><p>{currentWorkspace?.name} · 初始环境 {environment} · 仅手动运行</p></div></div>
        <div className="form-row"><label>工作流标识<input name="workflow_key" required pattern="[a-z][a-z0-9-]*" placeholder="例如 orders-quality" /></label><label>名称<input name="name" required minLength={2} placeholder="例如 订单转换与质量检查" /></label></div>
        <label>描述<textarea name="description" /></label>
        <label>负责人<input name="owner" /></label>
        {createError && <div className="inline-alert" role="alert">{createError}</div>}
        <div className="page-actions"><Button type="button" onClick={() => setShowCreate(false)}>取消</Button><Button type="submit" variant="primary" disabled={creating}>{creating ? '正在创建…' : '创建并编辑'}</Button></div>
      </form></Card>}
      {actionError && <div className="inline-alert" role="alert">{actionError}</div>}
      {workspaceLoading || loading ? <Card className="empty-state" role="status">正在加载工作流…</Card> : error ? <Card className="inline-alert" role="alert">{error}<Button size="small" onClick={() => { void load() }}>重试</Button></Card> : !workspaceId ? <Card className="empty-state">请先选择可用工作空间。</Card> : <Card className="list-card">
        <div className="list-toolbar"><label className="table-search"><Icon name="search" size={17} /><input value={query} onChange={(event) => setQuery(event.target.value)} placeholder="搜索名称、描述或负责人" aria-label="搜索工作流" /></label><span className="muted-text">共 {filtered.length} 条</span></div>
        {filtered.length === 0 ? <div className="empty-state"><Icon name="workflow" size={28} /><strong>{items.length === 0 ? '当前工作空间还没有工作流' : '没有匹配的工作流'}</strong><p>{items.length === 0 ? '新建工作流后，可编辑并发布简单定义。' : '请调整搜索词。'}</p></div> : <div className="table-wrap"><table className="data-table workflow-table"><thead><tr><th>工作流名称</th><th>状态</th><th>环境</th><th>负责人</th><th>当前版本</th><th>调度</th><th aria-label="操作" /></tr></thead><tbody>
          {filtered.map((workflow) => {
            const status = workflowStatus[workflow.status]
            return <tr key={workflow.id}>
              <td><button className="workflow-name-cell" onClick={() => onOpen(workflow.id)}><span className="workflow-list-icon"><Icon name="workflow" size={19} /></span><span><strong>{workflow.name}</strong><small>{workflow.description || workflow.workflow_key}</small><span className="tag-row"><Tag>ID {workflow.id}</Tag></span></span></button></td>
              <td><StatusBadge status={status.status} label={status.label} /></td>
              <td>{workflow.environment}</td><td>{workflow.owner || '—'}</td><td>{workflow.current_version > 0 ? `v${workflow.current_version}` : '未发布'}</td><td>{workflow.schedule === 'manual' ? '手动（已停用调度）' : workflow.schedule}</td>
              <td><div className="row-actions"><Button size="small" icon="play" disabled={!canEdit || workflow.current_version === 0 || runningId === workflow.id} onClick={() => { void run(workflow) }}>{runningId === workflow.id ? '创建中…' : '运行'}</Button><Button size="small" onClick={() => onOpen(workflow.id)}>编辑</Button></div></td>
            </tr>
          })}
        </tbody></table></div>}
      </Card>}
    </div>
  )
}
