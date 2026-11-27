import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react'
import { getErrorMessage, listWorkspaces, type Environment, type Workspace } from '../api/client'
import { WorkspaceContext } from './context'

export function WorkspaceProvider({ children }: { children: ReactNode }) {
  const refreshSequence = useRef(0)
  const [workspaces, setWorkspaces] = useState<Workspace[]>([])
  const [workspaceId, setWorkspaceId] = useState<number | null>(null)
  const [environment, setEnvironment] = useState<Environment>('production')
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')

  const refresh = useCallback(async () => {
    await Promise.resolve()
    const requestId = ++refreshSequence.current
    setLoading(true)
    setError('')
    try {
      const data = await listWorkspaces()
      if (requestId !== refreshSequence.current) return
      setWorkspaces(data)
      setWorkspaceId((current) => data.some((item) => item.id === current) ? current : data[0]?.id ?? null)
    } catch (cause) {
      if (requestId !== refreshSequence.current) return
      setWorkspaces([])
      setWorkspaceId(null)
      setError(getErrorMessage(cause, '无法加载工作空间'))
    } finally {
      if (requestId === refreshSequence.current) setLoading(false)
    }
  }, [])

  useEffect(() => {
    void Promise.resolve().then(refresh)
  }, [refresh])

  const currentWorkspace = workspaces.find((item) => item.id === workspaceId) ?? null

  return (
    <WorkspaceContext.Provider value={{
      workspaces,
      currentWorkspace,
      workspaceId,
      environment,
      loading,
      error,
      setWorkspaceId,
      setEnvironment,
      refresh,
    }}>
      {children}
    </WorkspaceContext.Provider>
  )
}
