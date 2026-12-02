import { createContext } from 'react'
import type { Environment, Workspace } from '../api/client'

export interface WorkspaceContextValue {
  workspaces: Workspace[]
  currentWorkspace: Workspace | null
  workspaceId: number | null
  environment: Environment
  loading: boolean
  error: string
  setWorkspaceId: (workspaceId: number) => void
  setEnvironment: (environment: Environment) => void
  refresh: () => Promise<void>
}

export const WorkspaceContext = createContext<WorkspaceContextValue | null>(null)
