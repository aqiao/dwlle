import { useContext } from 'react'
import { WorkspaceContext, type WorkspaceContextValue } from './context'

export function useWorkspace(): WorkspaceContextValue {
  const context = useContext(WorkspaceContext)
  if (!context) throw new Error('useWorkspace must be used within WorkspaceProvider')
  return context
}
