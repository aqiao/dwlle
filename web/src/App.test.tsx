import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import App from './App'
import { jsonResponse, mockCurrentUser } from './test/setup'

async function renderApp() {
  render(<App />)
  expect(await screen.findByRole('heading', { name: '工作台' })).toBeInTheDocument()
}

describe('application shell and prototype pages', () => {
  it('renders the dashboard without substituting demo Workspaces', async () => {
    await renderApp()

    expect(screen.getByText('云栖集团')).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: '工作台' })).toBeInTheDocument()
    expect(await screen.findByRole('option', { name: '无可用工作空间' })).toBeInTheDocument()
    expect(screen.getByRole('combobox', { name: '切换工作空间' })).toBeDisabled()
    expect(screen.getByRole('combobox', { name: '切换环境' })).toHaveValue('production')
  })

  it('walks through the existing solution installation prototype', async () => {
    const user = userEvent.setup()
    await renderApp()

    await user.click(screen.getByRole('button', { name: /^解决方案$/ }))
    await user.click(screen.getByRole('button', { name: '安装解决方案' }))
    expect(screen.getByRole('dialog', { name: '安装零售经营分析' })).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: '下一步' }))
    await user.click(screen.getByRole('button', { name: '下一步' }))
    await user.click(screen.getByRole('button', { name: '确认安装' }))

    expect(screen.getByRole('status')).toHaveTextContent('解决方案安装任务已创建（原型）')
  })

  it('keeps scenario, integration, market, and installed navigation', async () => {
    const user = userEvent.setup()
    await renderApp()

    await user.click(screen.getByRole('button', { name: /^业务场景$/ }))
    expect(screen.getByText('跨 工作流 依赖')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: '工作空间设置' }))
    expect(screen.getByText('FastMCP Server')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: /^场景模板$/ }))
    expect(screen.getByRole('heading', { name: '场景模板' })).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: /^已安装与更新$/ }))
    expect(screen.getByText('模板更新不会直接覆盖你的实例')).toBeInTheDocument()
  })

  it('opens personal settings and logs out', async () => {
    const user = userEvent.setup()
    await renderApp()
    await user.click(screen.getByRole('button', { name: '个人设置' }))
    expect(screen.getByRole('button', { name: '界面偏好' })).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: '退出登录' }))

    expect(await screen.findByRole('heading', { name: '登录数据治理平台' })).toBeInTheDocument()
    expect(sessionStorage.length).toBe(0)
  })

  it('loads Workspace options with the existing bearer token', async () => {
    const workspace = {
      id: 1,
      tenant_id: 'tenant-a',
      workspace_key: 'retail',
      name: '零售经营分析',
      description: '',
      environment: 'production',
      created_at: '2026-11-03T00:00:00',
      updated_at: '2026-11-03T00:00:00',
    }
    vi.mocked(fetch).mockImplementation((input) => Promise.resolve(jsonResponse(
      String(input).includes('/auth/me') ? mockCurrentUser : [workspace],
    )))

    await renderApp()

    expect(await screen.findByRole('option', { name: '零售经营分析' })).toBeInTheDocument()
    expect(vi.mocked(fetch)).toHaveBeenCalledWith('/api/v1/workspaces', expect.objectContaining({
      method: 'GET',
      headers: { Authorization: 'Bearer test-access-token' },
    }))
  })

  it('shows an API error instead of fallback Workspace data', async () => {
    vi.mocked(fetch).mockImplementation((input) => (
      String(input).includes('/auth/me')
        ? Promise.resolve(jsonResponse(mockCurrentUser))
        : Promise.reject(new Error('offline'))
    ))

    await renderApp()

    expect(await screen.findByRole('alert')).toHaveTextContent('工作空间加载失败：offline')
    expect(screen.queryByRole('option', { name: '零售经营分析' })).not.toBeInTheDocument()
  })

  it('shows the OIDC login page when no session exists', async () => {
    sessionStorage.clear()
    render(<App />)

    expect(await screen.findByRole('heading', { name: '登录数据治理平台' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '通过 OIDC 登录' })).toBeInTheDocument()
  })
})
