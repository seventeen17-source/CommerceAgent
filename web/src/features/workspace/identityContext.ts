/**
 * Workspace identity: who is using the workspace right now, and with what credential.
 *
 * Two decisions live here rather than in each page:
 *
 * 1. **The credential lives in memory only.** This project has no login endpoint by design (the
 *    authoritative role comes from Java's `users.role`), so the demo surface pastes a bearer token.
 *    A token in `localStorage` would outlive the tab and turn "I closed the page" into "the
 *    credential is still on a shared machine", so nothing here touches storage.
 * 2. **Every identity change bumps `generation`.** The workspace keys its views by that number, so
 *    switching identity remounts them: a response that arrives after the switch cannot repopulate
 *    the conversation, the candidate orders or the result card of the identity that is gone.
 *
 * `role` here is a *navigation* fact (which entries exist), never an authorization one. Java still
 * decides what each token may read or write; hiding an entry is convenience, not a control.
 *
 * The provider component lives in `IdentityProvider.tsx` (JSX) so this file exports no component and
 * stays Fast-Refresh friendly.
 */

import { createContext, useContext } from 'react'

export type WorkspaceRole = 'customer' | 'approver'

export type WorkspaceIdentity = {
  role: WorkspaceRole
  token: string
  /** T096: the authenticated user id, for display only. Absent before the first login. */
  userId?: string
}

export type IdentityState = WorkspaceIdentity & {
  /** Increments on every identity change; used as a React key so views cannot survive a switch. */
  generation: number
  /** True when a credential has been supplied, i.e. pages may call the APIs. */
  configured: boolean
  setIdentity: (next: WorkspaceIdentity) => void
  clearIdentity: () => void
}

export const NO_IDENTITY: WorkspaceIdentity = { role: 'customer', token: '' }

export const IdentityContext = createContext<IdentityState | null>(null)

export function useIdentity(): IdentityState {
  const value = useContext(IdentityContext)
  if (!value) throw new Error('useIdentity must be used inside IdentityProvider')
  return value
}
