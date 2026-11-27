import type { PageId } from '../types'
import { useWorkspace } from '../workspace/useWorkspace'
import { Icon } from './Icon'

interface TopbarProps {
  onOpenMobile: () => void
  onNavigate: (page: PageId) => void
}

export function Topbar({ onOpenMobile, onNavigate }: TopbarProps) {
  const {
    workspaces,
    workspaceId,
    environment,
    loading,
    error,
    setWorkspaceId,
    setEnvironment,
    refresh,
  } = useWorkspace()

  return (
    <header className="topbar">
      <div className="topbar-left">
        <button className="mobile-menu icon-button" aria-label="打开导航" onClick={onOpenMobile}><Icon name="menu" /></button>
        <label className="workspace-select"><span>当前空间</span><select
          aria-label="切换工作空间"
          aria-busy={loading}
          value={workspaceId ?? ''}
          disabled={loading || workspaces.length === 0}
          onChange={(event) => setWorkspaceId(Number(event.target.value))}
        >
          {loading && <option value="">加载中…</option>}
          {!loading && workspaces.length === 0 && <option value="">无可用工作空间</option>}
          {workspaces.map((workspace) => <option key={workspace.id} value={workspace.id}>{workspace.name}</option>)}
        </select></label>
        <label className="environment-select"><span>环境</span><select
          aria-label="切换环境"
          value={environment}
          onChange={(event) => setEnvironment(event.target.value as typeof environment)}
        >
          <option value="production">生产环境</option>
          <option value="development">开发环境</option>
          <option value="test">测试环境</option>
        </select></label>
        {error && <span className="workspace-api-status" role="alert">工作空间加载失败：{error}<button onClick={() => { void refresh() }}>重试</button></span>}
      </div>
      <div className="topbar-right">
        <label className="global-search">
          <Icon name="search" size={17} />
          <input aria-label="全局搜索" placeholder="搜索 工作流、数据表…" />
          <kbd>⌘ K</kbd>
        </label>
        <button className="icon-button notification-button" aria-label="通知"><Icon name="bell" size={19} /><span /></button>
        <button className="workspace-settings-button" aria-label="工作空间设置" onClick={() => onNavigate('integrations')}><Icon name="settings" size={17} /><span>工作空间设置</span></button>
      </div>
    </header>
  )
}
