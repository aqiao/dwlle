import type { Workspace } from '../api/client'
import type { CurrentUser, Role } from './types'

const roleRank: Record<Role, number> = {
  Viewer: 1,
  Developer: 2,
  Admin: 3,
}

export function getWorkspaceRole(user: CurrentUser | null, workspace: Workspace | null): Role | null {
  if (!user || !workspace) return null
  const membership = user.workspaces.find((item) => item.workspace_id === workspace.id)
  if (membership) return membership.role
  return user.tenants.find((item) => item.tenant_id === workspace.tenant_id)?.role ?? null
}

export function hasWorkspaceRole(
  user: CurrentUser | null,
  workspace: Workspace | null,
  minimumRole: Role,
): boolean {
  const role = getWorkspaceRole(user, workspace)
  return role !== null && roleRank[role] >= roleRank[minimumRole]
}
