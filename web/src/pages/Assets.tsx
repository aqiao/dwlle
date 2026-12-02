import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent } from 'react'
import {
  createDataAsset,
  getDatasetPreview,
  getDatasetSchema,
  getErrorMessage,
  listDataAssetBindings,
  listDataAssets,
  putDataAssetBinding,
  testDataSourceConnection,
  type ConnectionTestResult,
  type DataAsset,
  type DataAssetBinding,
  type DataAssetCreate,
  type DatasetPreview,
  type DatasetSchema,
  type Environment,
} from '../api/client'
import { hasWorkspaceRole } from '../auth/roles'
import { useAuth } from '../auth/useAuth'
import { Icon } from '../components/Icon'
import { Button, Card, PageHeader, StatusBadge, Tag } from '../components/UI'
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

function previewValue(value: unknown): string {
  if (value === null) return 'NULL'
  if (typeof value === 'object') return JSON.stringify(value)
  return String(value)
}

export function Assets({ fixedType, onNotify }: AssetsProps) {
  const { workspaceId, currentWorkspace, environment, loading: workspaceLoading } = useWorkspace()
  const { user } = useAuth()
  const canEdit = hasWorkspaceRole(user, currentWorkspace, 'Developer')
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
  const [schemaLoading, setSchemaLoading] = useState(false)
  const [schemaError, setSchemaError] = useState('')
  const [schemaResult, setSchemaResult] = useState<{ assetId: number; environment: Environment; data: DatasetSchema } | null>(null)
  const [previewLoading, setPreviewLoading] = useState(false)
  const [previewError, setPreviewError] = useState('')
  const [previewLimit, setPreviewLimit] = useState(100)
  const [previewResult, setPreviewResult] = useState<{ assetId: number; environment: Environment; data: DatasetPreview } | null>(null)
  const [connectionLoading, setConnectionLoading] = useState(false)
  const [connectionError, setConnectionError] = useState('')
  const [connectionResult, setConnectionResult] = useState<{ assetId: number; environment: Environment; data: ConnectionTestResult } | null>(null)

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

  useEffect(() => {
    void Promise.resolve().then(() => {
      setSchemaResult(null)
      setSchemaError('')
      setPreviewResult(null)
      setPreviewError('')
      setConnectionResult(null)
      setConnectionError('')
    })
  }, [environment, selectedAssetId])

  const create = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (!workspaceId || !canEdit) return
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
  const datasetBound = Boolean(currentBinding?.catalog && currentBinding.database_name && currentBinding.table_name)
  const saveBinding = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (!selected || !canEdit) return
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
      setSchemaResult(null)
      setPreviewResult(null)
      setConnectionResult(null)
      onNotify(`已保存${environmentLabels[environment]}绑定`)
    } catch (cause) {
      setBindingError(getErrorMessage(cause, '保存环境绑定失败'))
    } finally {
      setSavingBinding(false)
    }
  }

  const loadSchema = async () => {
    if (!selected || selected.asset_type !== 'dataset') return
    setSchemaLoading(true)
    setSchemaError('')
    try {
      const data = await getDatasetSchema(selected.id, environment)
      setSchemaResult({ assetId: selected.id, environment, data })
    } catch (cause) {
      setSchemaResult(null)
      setSchemaError(getErrorMessage(cause, '读取 Dataset Schema 失败'))
    } finally {
      setSchemaLoading(false)
    }
  }

  const loadPreview = async () => {
    if (!selected || selected.asset_type !== 'dataset') return
    setPreviewLoading(true)
    setPreviewError('')
    try {
      const data = await getDatasetPreview(selected.id, environment, previewLimit)
      setPreviewResult({ assetId: selected.id, environment, data })
    } catch (cause) {
      setPreviewResult(null)
      setPreviewError(getErrorMessage(cause, '读取 Dataset 预览失败'))
    } finally {
      setPreviewLoading(false)
    }
  }

  const testConnection = async () => {
    if (!selected || selected.asset_type !== 'datasource' || !canEdit) return
    setConnectionLoading(true)
    setConnectionError('')
    setConnectionResult(null)
    try {
      const data = await testDataSourceConnection(selected.id, environment)
      setConnectionResult({ assetId: selected.id, environment, data })
      if (data.status === 'succeeded') onNotify(`${selected.name}：${data.summary}`)
    } catch (cause) {
      setConnectionError(getErrorMessage(cause, '数据源连接测试失败'))
    } finally {
      setConnectionLoading(false)
    }
  }

  const title = fixedType ? '数据源' : '数据资产'
  const currentSchema = schemaResult && schemaResult.assetId === selected?.id && schemaResult.environment === environment ? schemaResult.data : null
  const currentPreview = previewResult && previewResult.assetId === selected?.id && previewResult.environment === environment ? previewResult.data : null
  const currentConnection = connectionResult && connectionResult.assetId === selected?.id && connectionResult.environment === environment ? connectionResult.data : null

  return (
    <div className="page assets-page">
      <PageHeader
        eyebrow="数据管理"
        title={title}
        description={fixedType ? '创建数据源资产并管理各环境的连接与 SecretRef 绑定。' : '统一创建数据源、数据集并管理独立的环境绑定。'}
        actions={<><Button icon="refresh" onClick={() => { void loadAssets() }} disabled={!workspaceId || listLoading}>刷新</Button><Button variant="primary" icon="plus" onClick={() => { setShowCreate(!showCreate); setCreateError('') }} disabled={!workspaceId || !canEdit}>创建{fixedType ? '数据源' : '资产'}</Button></>}
      />
      {!canEdit && workspaceId && <p className="form-help">当前角色可读取资产、Schema 和预览；创建、绑定与连接测试需要 Developer 或 Admin 角色。</p>}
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
              <label>SecretRef<input name="secret_ref" defaultValue={currentBinding?.secret_ref ?? ''} placeholder="例如 dwlle/test/orders；不要输入明文密码" readOnly={!canEdit} /></label>
              {selected.asset_type === 'dataset' ? <div className="form-row three-columns"><label>Catalog<input name="catalog" defaultValue={currentBinding?.catalog ?? ''} placeholder="iceberg" readOnly={!canEdit} /></label><label>数据库<input name="database_name" defaultValue={currentBinding?.database_name ?? ''} placeholder="curated" readOnly={!canEdit} /></label><label>数据表<input name="table_name" defaultValue={currentBinding?.table_name ?? ''} placeholder="orders" readOnly={!canEdit} /></label></div> : <div className="form-row"><label>主机<input name="host" defaultValue={String(currentBinding?.connection_config.host ?? '')} placeholder="trino" readOnly={!canEdit} /></label><label>端口<input name="port" type="number" min="1" max="65535" defaultValue={Number(currentBinding?.connection_config.port ?? 8080)} readOnly={!canEdit} /></label></div>}
              {bindingError && <div className="inline-alert" role="alert">{bindingError}</div>}
              {canEdit && <div className="page-actions"><Button type="submit" variant="primary" disabled={savingBinding}>{savingBinding ? '正在保存…' : `保存${environmentLabels[environment]}绑定`}</Button></div>}
            </form>
          </>}
        </Card>}
        {selected?.asset_type === 'dataset' && <Card className="dataset-explorer-card">
          <div className="card-header"><div><h2>Schema 与数据预览</h2><p>使用{environmentLabels[environment]}的 DatasetBinding 执行只读元数据查询和 SELECT 预览。</p></div><Tag tone="blue">{environment}</Tag></div>
          {currentBinding ? <p className="binding-physical-name"><code>{currentBinding.catalog || '—'}.{currentBinding.database_name || '—'}.{currentBinding.table_name || '—'}</code></p> : <p className="form-help">当前环境尚未绑定物理表，请先完成 Catalog、数据库和数据表绑定。</p>}
          <div className="dataset-actions">
            <Button icon="eye" disabled={!datasetBound || schemaLoading} onClick={() => { void loadSchema() }}>{schemaLoading ? '正在读取 Schema…' : '读取 Schema'}</Button>
            <label>预览行数<input aria-label="预览行数" type="number" min={1} max={1000} value={previewLimit} onChange={(event) => setPreviewLimit(Number(event.target.value))} /></label>
            <Button icon="eye" disabled={!datasetBound || previewLoading || !Number.isInteger(previewLimit) || previewLimit < 1 || previewLimit > 1000} onClick={() => { void loadPreview() }}>{previewLoading ? '正在预览…' : '预览数据'}</Button>
          </div>
          {schemaError && <div className="inline-alert" role="alert">{schemaError}</div>}
          {previewError && <div className="inline-alert" role="alert">{previewError}</div>}
          {currentSchema && <div className="dataset-result"><h3>Schema（{currentSchema.columns.length} 列）</h3>{currentSchema.columns.length === 0 ? <p className="muted-text">后端未返回字段。</p> : <div className="table-wrap"><table className="data-table"><thead><tr><th>字段</th><th>类型</th><th>可空</th></tr></thead><tbody>{currentSchema.columns.map((column) => <tr key={column.name}><td><code>{column.name}</code></td><td>{column.type}</td><td>{column.nullable ? '是' : '否'}</td></tr>)}</tbody></table></div>}</div>}
          {currentPreview && <div className="dataset-result"><h3>数据预览（返回 {currentPreview.row_count} 行）</h3>{currentPreview.columns.length === 0 ? <p className="muted-text">后端未返回预览字段。</p> : <div className="table-wrap"><table className="data-table"><thead><tr>{currentPreview.columns.map((column) => <th key={column.name}>{column.name}<small>{column.type}</small></th>)}</tr></thead><tbody>{currentPreview.rows.map((row, rowIndex) => <tr key={rowIndex}>{currentPreview.columns.map((column, columnIndex) => <td key={column.name}>{previewValue(row[columnIndex])}</td>)}</tr>)}</tbody></table></div>}</div>}
        </Card>}
        {selected?.asset_type === 'datasource' && <Card className="connection-test-card">
          <div className="card-header"><div><h2>连接测试</h2><p>通过 dwlle-api 使用{environmentLabels[environment]}绑定和 SecretRef 执行 SELECT 1；不会向浏览器返回凭据。</p></div><Button icon="play" disabled={!canEdit || !currentBinding || connectionLoading} onClick={() => { void testConnection() }}>{connectionLoading ? '正在测试…' : '测试连接'}</Button></div>
          {connectionError && <div className="inline-alert" role="alert">{connectionError}</div>}
          {currentConnection && <div className={currentConnection.status === 'succeeded' ? 'connection-test-result succeeded' : 'connection-test-result failed'} role="status"><StatusBadge status={currentConnection.status === 'succeeded' ? 'success' : 'failed'} label={currentConnection.status} /><span>{currentConnection.summary}</span></div>}
        </Card>}
      </>}
    </div>
  )
}
