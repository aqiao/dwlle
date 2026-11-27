import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent } from 'react'
import {
  createDataAsset,
  getErrorMessage,
  listDataAssetBindings,
  listDataAssets,
  putDataAssetBinding,
  type DataAsset,
  type DataAssetBinding,
  type DataAssetCreate,
} from '../api/client'
import { Icon } from '../components/Icon'
import { Button, Card, PageHeader, Tag } from '../components/UI'
import { useWorkspace } from '../workspace/useWorkspace'

const environmentLabels = {
  development: '开发环境',
  test: '测试环境',
  production: '生产环境',
}

interface AssetsProps {
  fixedType?: 'datasource'
  onNotify: (message: string) => void
}

export function Assets({ fixedType, onNotify }: AssetsProps) {
  const { workspaceId, currentWorkspace, environment, loading: workspaceLoading } = useWorkspace()
  const loadSequence = useRef(0)
  const [assets, setAssets] = useState<DataAsset[]>([])
  const [listLoading, setListLoading] = useState(false)
  const [listError, setListError] = useState('')
  const [query, setQuery] = useState('')
  const [type, setType] = useState<'all' | 'datasource' | 'dataset'>('all')
  const [selectedId, setSelectedId] = useState<number | null>(null)
  const [bindings, setBindings] = useState<DataAssetBinding[]>([])
  const [bindingsLoading, setBindingsLoading] = useState(false)
  const [bindingsError, setBindingsError] = useState('')
  const [showCreate, setShowCreate] = useState(false)
  const [creating, setCreating] = useState(false)
  const [createError, setCreateError] = useState('')
  const [savingBinding, setSavingBinding] = useState(false)
  const [bindingError, setBindingError] = useState('')

  const loadAssets = useCallback(async () => {
    await Promise.resolve()
    const requestId = ++loadSequence.current
    if (!workspaceId) {
      setAssets([])
      return
    }
    setListLoading(true)
    setListError('')
    try {
      const data = await listDataAssets(workspaceId)
      if (requestId === loadSequence.current) setAssets(data)
    } catch (cause) {
      if (requestId !== loadSequence.current) return
      setAssets([])
      setListError(getErrorMessage(cause, '无法加载数据资产'))
    } finally {
      if (requestId === loadSequence.current) setListLoading(false)
    }
  }, [workspaceId])

  useEffect(() => {
    void Promise.resolve().then(loadAssets)
  }, [loadAssets])

  const visibleAssets = useMemo(() => assets.filter((asset) => {
    const expectedType = fixedType ?? type
    const matchesType = expectedType === 'all' || asset.asset_type === expectedType
    const text = `${asset.name}${asset.asset_key}${asset.owner}`.toLowerCase()
    return matchesType && text.includes(query.toLowerCase())
  }), [assets, fixedType, query, type])
  const selected = visibleAssets.find((asset) => asset.id === selectedId) ?? visibleAssets[0] ?? null
  const selectedAssetId = selected?.id ?? null

  useEffect(() => {
    let active = true
    const loadBindings = async () => {
      await Promise.resolve()
      if (!active) return
      if (!selectedAssetId) {
        setBindings([])
        setBindingsError('')
        return
      }
      setBindingsLoading(true)
      setBindingsError('')
      try {
        const data = await listDataAssetBindings(selectedAssetId)
        if (active) setBindings(data)
      } catch (cause) {
        if (!active) return
        setBindings([])
        setBindingsError(getErrorMessage(cause, '无法加载环境绑定'))
      } finally {
        if (active) setBindingsLoading(false)
      }
    }
    void loadBindings()
    return () => { active = false }
  }, [selectedAssetId])

  const create = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (!workspaceId) return
    const form = new FormData(event.currentTarget)
    setCreating(true)
    setCreateError('')
    const payload: DataAssetCreate = {
      workspace_id: workspaceId,
      asset_key: String(form.get('asset_key') ?? '').trim(),
      name: String(form.get('name') ?? '').trim(),
      asset_type: fixedType ?? String(form.get('asset_type') ?? 'dataset') as 'datasource' | 'dataset',
      description: String(form.get('description') ?? '').trim(),
      owner: String(form.get('owner') ?? '').trim(),
      tags: String(form.get('tags') ?? '').split(',').map((tag) => tag.trim()).filter(Boolean),
      config: {},
    }
    try {
      const asset = await createDataAsset(payload)
      setAssets((current) => [...current, asset])
      setSelectedId(asset.id)
      setShowCreate(false)
      onNotify(`数据资产「${asset.name}」已创建`)
    } catch (cause) {
      setCreateError(getErrorMessage(cause, '创建数据资产失败'))
    } finally {
      setCreating(false)
    }
  }

  const currentBinding = bindings.find((binding) => binding.environment === environment)
  const saveBinding = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (!selected) return
    const form = new FormData(event.currentTarget)
    setSavingBinding(true)
    setBindingError('')
    const host = String(form.get('host') ?? '').trim()
    const port = Number(form.get('port') ?? 0)
    try {
      const binding = await putDataAssetBinding(selected.id, environment, {
        secret_ref: String(form.get('secret_ref') ?? '').trim(),
        catalog: String(form.get('catalog') ?? '').trim(),
        database_name: String(form.get('database_name') ?? '').trim(),
        table_name: String(form.get('table_name') ?? '').trim(),
        connection_config: selected.asset_type === 'datasource' ? { host, port } : {},
      })
      setBindings((current) => [...current.filter((item) => item.environment !== environment), binding])
      onNotify(`已保存${environmentLabels[environment]}绑定`)
    } catch (cause) {
      setBindingError(getErrorMessage(cause, '保存环境绑定失败'))
    } finally {
      setSavingBinding(false)
    }
  }

  const title = fixedType ? '数据源' : '数据资产'
  return (
    <div className="page assets-page">
      <PageHeader
        eyebrow="数据管理"
        title={title}
        description={fixedType ? '创建数据源资产并管理各环境的连接与 SecretRef 绑定。' : '统一创建数据源、数据集并管理独立的环境绑定。'}
        actions={<><Button icon="refresh" onClick={() => { void loadAssets() }} disabled={!workspaceId || listLoading}>刷新</Button><Button variant="primary" icon="plus" onClick={() => { setShowCreate(!showCreate); setCreateError('') }} disabled={!workspaceId}>创建{fixedType ? '数据源' : '资产'}</Button></>}
      />
      {showCreate && <Card className="integration-form-card">
        <form className="integration-form" onSubmit={create}>
          <div className="section-heading"><div><h2>创建{fixedType ? '数据源' : '数据资产'}</h2><p>当前工作空间：{currentWorkspace?.name}</p></div></div>
          <div className="form-row"><label>资产标识<input name="asset_key" required pattern="[a-z][a-z0-9_-]*" placeholder="例如 orders" /></label><label>名称<input name="name" required placeholder="例如 订单数据集" /></label></div>
          {!fixedType && <label>资产类型<select name="asset_type" defaultValue="dataset"><option value="dataset">数据集</option><option value="datasource">数据源</option></select></label>}
          <div className="form-row"><label>负责人<input name="owner" /></label><label>标签（逗号分隔）<input name="tags" /></label></div>
          <label>描述<textarea name="description" /></label>
          {createError && <div className="inline-alert" role="alert">{createError}</div>}
          <div className="page-actions"><Button type="button" onClick={() => setShowCreate(false)}>取消</Button><Button type="submit" variant="primary" disabled={creating}>{creating ? '正在创建…' : '确认创建'}</Button></div>
        </form>
      </Card>}
      {workspaceLoading || listLoading ? <Card className="empty-state" role="status">正在加载{title}…</Card> : listError ? <Card className="inline-alert" role="alert">{listError}<Button size="small" onClick={() => { void loadAssets() }}>重试</Button></Card> : !workspaceId ? <Card className="empty-state">请先选择可用工作空间。</Card> : <>
        <Card className="list-card">
          <div className="list-toolbar"><div className="toolbar-left"><label className="table-search"><Icon name="search" size={16} /><input aria-label="搜索数据资产" value={query} onChange={(event) => setQuery(event.target.value)} placeholder="搜索名称、标识或负责人" /></label>{!fixedType && <select aria-label="资产类型筛选" value={type} onChange={(event) => setType(event.target.value as typeof type)}><option value="all">全部类型</option><option value="datasource">数据源</option><option value="dataset">数据集</option></select>}</div><span className="muted-text">共 {visibleAssets.length} 项</span></div>
          {visibleAssets.length === 0 ? <div className="empty-state"><Icon name="assets" size={28} /><strong>{assets.length === 0 ? '当前工作空间还没有数据资产' : '没有匹配的数据资产'}</strong><p>{assets.length === 0 ? '创建数据源或数据集后，再配置环境绑定。' : '请调整搜索或类型筛选。'}</p></div> : <div className="table-wrap"><table className="data-table"><thead><tr><th>资产</th><th>类型</th><th>负责人</th><th>标签</th></tr></thead><tbody>{visibleAssets.map((asset) => <tr key={asset.id} className={`clickable-row ${selected?.id === asset.id ? 'selected-row' : ''}`} onClick={() => setSelectedId(asset.id)}><td><div className="run-name-cell"><strong>{asset.name}</strong><small>{asset.asset_key} · ID {asset.id}</small></div></td><td><Tag tone={asset.asset_type === 'dataset' ? 'blue' : 'default'}>{asset.asset_type === 'dataset' ? '数据集' : asset.asset_type === 'datasource' ? '数据源' : '文件'}</Tag></td><td>{asset.owner || '—'}</td><td>{asset.tags.length > 0 ? asset.tags.join('、') : '—'}</td></tr>)}</tbody></table></div>}
        </Card>
        {selected && <Card className="binding-card">
          <div className="card-header"><div><h2>{selected.name} · 环境绑定</h2><p>{selected.description || '未填写描述'}。绑定按环境独立保存，SecretRef 仅为引用。</p></div><Tag>{environmentLabels[environment]}</Tag></div>
          {bindingsLoading ? <div className="empty-state" role="status">正在加载环境绑定…</div> : bindingsError ? <div className="inline-alert" role="alert">{bindingsError}</div> : <>
            <div className="binding-summary">{(Object.keys(environmentLabels) as Array<keyof typeof environmentLabels>).map((item) => <span key={item} className={bindings.some((binding) => binding.environment === item) ? 'bound' : ''}>{environmentLabels[item]}：{bindings.some((binding) => binding.environment === item) ? '已绑定' : '未绑定'}</span>)}</div>
            <form key={`${selected.id}-${environment}-${currentBinding ? 'bound' : 'empty'}`} className="integration-form" onSubmit={saveBinding}>
              <label>SecretRef<input name="secret_ref" defaultValue={currentBinding?.secret_ref ?? ''} placeholder="例如 dwlle/test/orders；不要输入明文密码" /></label>
              {selected.asset_type === 'dataset' ? <div className="form-row three-columns"><label>Catalog<input name="catalog" defaultValue={currentBinding?.catalog ?? ''} placeholder="iceberg" /></label><label>数据库<input name="database_name" defaultValue={currentBinding?.database_name ?? ''} placeholder="curated" /></label><label>数据表<input name="table_name" defaultValue={currentBinding?.table_name ?? ''} placeholder="orders" /></label></div> : <div className="form-row"><label>主机<input name="host" defaultValue={String(currentBinding?.connection_config.host ?? '')} placeholder="trino" /></label><label>端口<input name="port" type="number" min="1" max="65535" defaultValue={Number(currentBinding?.connection_config.port ?? 8080)} /></label></div>}
              {bindingError && <div className="inline-alert" role="alert">{bindingError}</div>}
              <div className="page-actions"><Button type="submit" variant="primary" disabled={savingBinding}>{savingBinding ? '正在保存…' : `保存${environmentLabels[environment]}绑定`}</Button></div>
            </form>
          </>}
        </Card>}
      </>}
    </div>
  )
}
