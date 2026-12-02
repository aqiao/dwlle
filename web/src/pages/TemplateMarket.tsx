import { useCallback, useEffect, useState, type FormEvent } from 'react'
import {
  createWorkflowFromTrinoCtasQualityTemplate,
  getErrorMessage,
  listDataAssets,
  type DataAsset,
} from '../api/client'
import { hasWorkspaceRole } from '../auth/roles'
import { useAuth } from '../auth/useAuth'
import { Icon } from '../components/Icon'
import { Button, Card, PageHeader, Tag } from '../components/UI'
import { useWorkspace } from '../workspace/useWorkspace'

interface TemplateMarketProps {
  kind: 'scenario' | 'workflow'
  onOpenWorkflow: (id: number) => void
  onNotify: (message: string) => void
}

const scenarioTemplates = [
  { name: '订单履约分析', author: 'dwlle 官方', description: '订单与库存入湖、履约宽表转换、质量检查和业务就绪监控', version: 'v1.3.0', installs: 286, workflows: 4, tags: ['MySQL', 'Trino', '质量'], rating: '4.9' },
  { name: '营销活动归因', author: '林夏数据', description: '活动投放、订单转化、渠道归因和营销日报完整场景', version: 'v1.1.2', installs: 142, workflows: 3, tags: ['营销', 'Iceberg'], rating: '4.8' },
  { name: '客户流失预警', author: '数智实验室', description: '客户行为整合、流失特征加工、评分数据集和结果验证', version: 'v0.9.5', installs: 87, workflows: 5, tags: ['客户', 'PostgreSQL'], rating: '4.7' },
]

const workflowTemplates = [
  { name: 'MySQL 每日增量入湖', author: 'dwlle 官方', description: '按更新时间增量读取业务表，以幂等方式写入 S3 Iceberg', version: 'v2.1.0', installs: 512, workflows: 1, tags: ['SeaTunnel', 'MySQL'], rating: '4.9' },
  { name: 'PostgreSQL 全量归档', author: '数据工坊', description: '全量抽取 PostgreSQL 表并生成带快照日期的归档数据集', version: 'v1.4.1', installs: 204, workflows: 1, tags: ['PostgreSQL', 'Iceberg'], rating: '4.8' },
]

export function TemplateMarket({ kind, onOpenWorkflow, onNotify }: TemplateMarketProps) {
  const { workspaceId, currentWorkspace, environment } = useWorkspace()
  const { user } = useAuth()
  const canEdit = hasWorkspaceRole(user, currentWorkspace, 'Developer')
  const [showBuiltIn, setShowBuiltIn] = useState(false)
  const [datasets, setDatasets] = useState<DataAsset[]>([])
  const [datasetError, setDatasetError] = useState('')
  const [creating, setCreating] = useState(false)
  const [createError, setCreateError] = useState('')
  const isScenario = kind === 'scenario'
  const templates = isScenario ? scenarioTemplates : workflowTemplates
  const title = isScenario ? '场景模板' : '工作流模板'

  const loadDatasets = useCallback(async () => {
    if (isScenario || !workspaceId) {
      setDatasets([])
      return
    }
    setDatasetError('')
    try {
      const assets = await listDataAssets(workspaceId)
      setDatasets(assets.filter((asset) => asset.asset_type === 'dataset'))
    } catch (cause) {
      setDatasets([])
      setDatasetError(getErrorMessage(cause, '无法加载模板所需数据集'))
    }
  }, [isScenario, workspaceId])

  useEffect(() => {
    void Promise.resolve().then(loadDatasets)
  }, [loadDatasets])

  const createBuiltIn = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (!workspaceId || !canEdit) return
    const form = new FormData(event.currentTarget)
    setCreating(true)
    setCreateError('')
    try {
      const result = await createWorkflowFromTrinoCtasQualityTemplate({
        workspace_id: workspaceId,
        scenario_id: null,
        workflow_key: String(form.get('workflow_key') ?? '').trim(),
        name: String(form.get('name') ?? '').trim(),
        description: String(form.get('description') ?? '').trim(),
        schedule: 'manual',
        owner: String(form.get('owner') ?? '').trim(),
        environment,
        dataset_asset_id: Number(form.get('dataset_asset_id')),
        source_table: String(form.get('source_table') ?? '').trim(),
        target_table: String(form.get('target_table') ?? '').trim(),
        column: String(form.get('column') ?? '').trim(),
      })
      onNotify(`已从 trino-ctas-quality 创建工作流 #${result.workflow.id}（${result.workflow.status}），请检查并发布`)
      onOpenWorkflow(result.workflow.id)
    } catch (cause) {
      setCreateError(getErrorMessage(cause, '从内置模板创建工作流失败'))
    } finally {
      setCreating(false)
    }
  }

  return (
    <div className="page template-market-page">
      <PageHeader eyebrow="方案市场" title={title} description={`发现、评估和安装其他用户共享的${title}，不显示企业运行实例。`} actions={<Button icon="download">我的发布</Button>} />
      <div className="market-notice"><Icon name="shield" size={19} /><div><strong>共享模板默认只读</strong><p>安装后才会在你的工作空间生成独立实例，本地修改不会影响上游模板。</p></div><Button size="small" icon="download">查看已安装</Button></div>
      {!isScenario && <Card className="built-in-template-card">
        <div className="card-header"><div><div className="tag-row"><Tag tone="blue">内置模板</Tag><Tag>trino-ctas-quality</Tag></div><h2>Trino CTAS 与非空质量检查</h2><p>通过公共 API 创建包含 CTAS Trino SQL 和质量检查的草稿工作流；不会自动发布或运行。</p></div><Button variant="primary" icon="plus" disabled={!workspaceId || !canEdit} onClick={() => { setShowBuiltIn(!showBuiltIn); setCreateError('') }}>使用内置模板</Button></div>
        {!canEdit && workspaceId && <p className="form-help">从模板创建需要 Developer 或 Admin 角色。</p>}
        {datasetError && <div className="inline-alert" role="alert">{datasetError}<Button size="small" onClick={() => { void loadDatasets() }}>重试</Button></div>}
        {showBuiltIn && <form className="integration-form built-in-template-form" onSubmit={createBuiltIn}>
          <div className="form-row"><label>工作流标识<input name="workflow_key" required pattern="[a-z][a-z0-9-]*" placeholder="orders-ctas-quality" /></label><label>名称<input name="name" required minLength={2} placeholder="订单 CTAS 与质量检查" /></label></div>
          <label>描述<textarea name="description" /></label>
          <div className="form-row"><label>负责人<input name="owner" /></label><label>输出数据集<select name="dataset_asset_id" required defaultValue=""><option value="" disabled>请选择 Dataset</option>{datasets.map((asset) => <option key={asset.id} value={asset.id}>{asset.name}（ID {asset.id}）</option>)}</select></label></div>
          <div className="form-row"><label>源表<input name="source_table" required placeholder="iceberg.raw.orders" /></label><label>目标表<input name="target_table" required placeholder="iceberg.curated.orders" /></label></div>
          <label>非空检查字段<input name="column" required pattern="[A-Za-z_][A-Za-z0-9_]*" placeholder="id" /></label>
          <p className="form-help">当前空间：{currentWorkspace?.name} · 环境：{environment}。源表和目标表必须是不同的一至三段 SQL 标识符。</p>
          {datasets.length === 0 && !datasetError && <p className="form-help">当前工作空间没有 Dataset，请先创建输出数据集。</p>}
          {createError && <div className="inline-alert" role="alert">{createError}</div>}
          <div className="page-actions"><Button type="button" onClick={() => setShowBuiltIn(false)}>取消</Button><Button type="submit" variant="primary" disabled={creating || datasets.length === 0}>{creating ? '正在创建…' : '创建草稿工作流'}</Button></div>
        </form>}
      </Card>}
      <div className="market-filter-bar"><div><button className="active">全部</button><button>官方认证</button><button>社区精选</button><button>最近更新</button></div><label className="table-search"><Icon name="search" size={16} /><input aria-label={`搜索${title}`} placeholder={`搜索${title}`} /></label></div>
      <div className="template-grid">
        {templates.map((template, index) => <Card className="template-card" key={template.name}>
          <div className="template-card-top"><span className={`template-kind-icon ${isScenario ? 'scenario' : 'workflow'}`}><Icon name={isScenario ? 'workflow' : 'layers'} size={22} /></span><div><Tag tone={index === 0 ? 'blue' : 'default'}>{index === 0 ? '官方认证' : '社区模板'}</Tag><span className="template-rating">★ {template.rating}</span></div></div>
          <h2>{template.name}</h2><div className="template-author"><span className="author-avatar">{template.author.slice(0, 1)}</span>{template.author}<span>·</span>{template.version}</div>
          <p>{template.description}</p>
          <div className="solution-card-tags">{template.tags.map((tag) => <Tag key={tag}>{tag}</Tag>)}</div>
          <div className="template-compatibility"><Icon name="check" size={14} /><span>与当前 EKS / Trino 环境兼容</span></div>
          <div className="template-stats"><span>{isScenario ? `${template.workflows} 条 工作流` : '单 工作流'}</span><span><Icon name="download" size={13} />{template.installs} 次安装</span></div>
          <div className="solution-card-footer"><Button size="small" icon="eye">查看定义</Button><Button size="small" variant="primary" icon="download" onClick={() => onNotify(`${template.name} 已进入安装流程（原型）`)}>安装模板</Button></div>
        </Card>)}
      </div>
      <div className="market-lifecycle"><div><span>1</span><strong>发现只读模板</strong></div><Icon name="chevron" size={15} /><div><span>2</span><strong>安装到指定环境</strong></div><Icon name="chevron" size={15} /><div><span>3</span><strong>在工作空间使用</strong></div><Icon name="chevron" size={15} /><div><span>4</span><strong>本地修改与升级</strong></div></div>
    </div>
  )
}
