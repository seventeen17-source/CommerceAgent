/**
 * Holds the workspace identity in memory and publishes it to the shell and its pages.
 * See `identityContext.ts` for why nothing here is persisted.
 */

import { useCallback, useMemo, useState, type ReactNode } from 'react'

import {
  IdentityContext,
  NO_IDENTITY,
  type IdentityState,
  type WorkspaceIdentity,
} from './identityContext'

export function IdentityProvider({ children }: { children: ReactNode }) {
  const [identity, setIdentityState] = useState<WorkspaceIdentity>(NO_IDENTITY)
  const [generation, setGeneration] = useState(0)

  const setIdentity = useCallback((next: WorkspaceIdentity) => {
    setIdentityState(next)
    setGeneration((value) => value + 1)
  }, [])

  const clearIdentity = useCallback(() => {
    setIdentityState(NO_IDENTITY)
    setGeneration((value) => value + 1)
  }, [])

  const value = useMemo<IdentityState>(
    () => ({
      ...identity,
      generation,
      configured: identity.token.trim().length > 0,
      setIdentity,
      clearIdentity,
    }),
    [identity, generation, setIdentity, clearIdentity],
  )

  return <IdentityContext.Provider value={value}>{children}</IdentityContext.Provider>
}
