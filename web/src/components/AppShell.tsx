import { useState, type ReactNode } from 'react'
import type { CurrentUser } from '../auth/types'
import type { PageId } from '../types'
import { Sidebar } from './Sidebar'
import { Topbar } from './Topbar'

interface AppShellProps {
  activePage: PageId
  onNavigate: (page: PageId) => void
  user: CurrentUser
  onLogout: () => void
  children: ReactNode
}

export function AppShell({ activePage, onNavigate, user, onLogout, children }: AppShellProps) {
  const [mobileOpen, setMobileOpen] = useState(false)

  const navigate = (page: PageId) => {
    onNavigate(page)
    setMobileOpen(false)
  }

  return (
    <div className="app-shell">
      {mobileOpen && <button className="sidebar-backdrop" aria-label="关闭导航" onClick={() => setMobileOpen(false)} />}
      <Sidebar activePage={activePage} mobileOpen={mobileOpen} onClose={() => setMobileOpen(false)} onNavigate={navigate} user={user} onLogout={onLogout} />
      <div className="main-frame">
        <Topbar onOpenMobile={() => setMobileOpen(true)} onNavigate={navigate} />
        <main className="main-content">{children}</main>
      </div>
    </div>
  )
}
