/**
 * The three states every panel in this workspace has to be able to show, as components rather than
 * ad-hoc paragraphs, so a new panel cannot quietly skip one of them.
 *
 * They carry accessibility semantics on purpose: a loading panel is `role="status"` (politely
 * announced) and a failure is `role="alert"` (announced immediately). Colour alone never carries the
 * meaning -- each state is a sentence a customer can read.
 */

import type { ReactNode } from 'react'

export function LoadingState({ label = '正在读取…' }: { label?: string }) {
  return (
    <p className="ws-state ws-state-loading" role="status">
      {label}
    </p>
  )
}

export function EmptyState({
  title,
  hint,
  action,
}: {
  title: string
  hint?: string
  action?: ReactNode
}) {
  return (
    <div className="ws-state ws-state-empty">
      <p className="ws-state-title">{title}</p>
      {hint ? <p className="ws-state-hint">{hint}</p> : null}
      {action ? <div className="ws-state-action">{action}</div> : null}
    </div>
  )
}

export function ErrorState({ title, hint }: { title: string; hint?: string }) {
  return (
    <div className="ws-state ws-state-error" role="alert">
      <p className="ws-state-title">{title}</p>
      {hint ? <p className="ws-state-hint">{hint}</p> : null}
    </div>
  )
}
