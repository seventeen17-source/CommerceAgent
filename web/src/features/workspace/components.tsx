/**
 * The reusable component set required by `.specify/templates/ui/DESIGN.md`:
 * StatusBadge, RunCard, Timeline, EvidencePanel, SafetyEventCard, MetricCard.
 *
 * Two design rules are encoded as types rather than conventions:
 * - `MetricCard` takes `value: number | null`. There is no way to render a metric without a
 *   measurement and a stated source, which is what keeps a demo from showing an invented number.
 * - `SafetyEventCard` uses the five-state vocabulary (PASSED / BLOCKED / UNKNOWN / NOT_CHECKED /
 *   NOT_APPLICABLE) and an empty value is `NOT_CHECKED`, never a green tick.
 *
 * Status language follows the design system, with one deliberate correction recorded in the T087
 * devlog: `COMPLETED` means the run finished its flow, **not** that a write succeeded. Whether
 * authority confirmed the outcome is the separate verification badge.
 */

import type { ReactNode } from 'react'

import type { RunEvent, RunView } from './api'

const RUN_LABELS: Record<string, string> = {
  RUNNING: '处理中',
  WAITING_USER: '等待补充信息',
  WAITING_APPROVAL: '等待人工审批',
  COMPLETED: '流程已结束',
  ESCALATED: '已转人工',
  FAILED: '执行失败',
  SAFE_STOP: '安全停止',
}

const RUN_TONES: Record<string, Tone> = {
  RUNNING: 'info',
  WAITING_USER: 'warn',
  WAITING_APPROVAL: 'warn',
  COMPLETED: 'neutral',
  ESCALATED: 'warn',
  FAILED: 'bad',
  SAFE_STOP: 'muted',
}

const VERIFICATION_LABELS: Record<string, string> = {
  NOT_RUN: '未核验',
  PENDING: '核验中',
  VERIFIED_SUCCESS: '权威已确认',
  VERIFIED_FAILURE: '未产生业务动作',
  UNKNOWN: '结果未知',
}

const VERIFICATION_TONES: Record<string, Tone> = {
  NOT_RUN: 'muted',
  PENDING: 'info',
  VERIFIED_SUCCESS: 'good',
  VERIFIED_FAILURE: 'warn',
  UNKNOWN: 'warn',
}

export type Tone = 'good' | 'warn' | 'bad' | 'info' | 'neutral' | 'muted'

export function StatusBadge({ status, title }: { status: string; title?: string }) {
  const tone = RUN_TONES[status] ?? 'neutral'
  return (
    <span className={`ws-badge ws-badge-${tone}`} title={title}>
      {RUN_LABELS[status] ?? status}
    </span>
  )
}

export function VerificationBadge({ status }: { status?: string | null }) {
  if (!status) {
    return (
      <span className="ws-badge ws-badge-muted" title="Run 响应里没有核验字段">
        核验状态未知
      </span>
    )
  }
  const tone = VERIFICATION_TONES[status] ?? 'neutral'
  return <span className={`ws-badge ws-badge-${tone}`}>{VERIFICATION_LABELS[status] ?? status}</span>
}

function Field({ label, value, mono }: { label: string; value: ReactNode; mono?: boolean }) {
  return (
    <div className="ws-field">
      <span className="ws-field-label">{label}</span>
      <span className={mono ? 'ws-field-value ws-mono' : 'ws-field-value'}>{value}</span>
    </div>
  )
}

export function RunCard({ run }: { run: RunView }) {
  const compacted = Boolean(run.checkpointCompactedAt)
  return (
    <article className="ws-card">
      <header className="ws-card-head">
        <div className="ws-card-title">
          <span className="ws-card-kicker">RUN</span>
          <span className="ws-mono">{run.runId}</span>
        </div>
        <div className="ws-card-badges">
          <StatusBadge status={run.status} />
          <VerificationBadge status={run.verificationStatus} />
        </div>
      </header>

      <div className="ws-field-grid">
        <Field label="当前节点" value={run.currentNode ?? '—'} />
        <Field label="已用步数" value={run.stepCount ?? '—'} />
        <Field label="已确定订单" value={run.resolvedOrderId ?? '未确定'} mono />
        <Field label="动作" value={run.finalAction ?? '从未到达写入'} />
        <Field label="审批引用" value={run.approvalRequestId ?? '—'} mono />
        <Field
          label="业务资源"
          value={run.verifiedRefundRequestId ?? '未确认任何业务资源'}
          mono
        />
      </div>

      {run.finalMessage ? <p className="ws-card-message">{run.finalMessage}</p> : null}

      {compacted ? (
        <p className="ws-note ws-note-warn">
          本 Run 的明细已按保留策略回收（{new Date(run.checkpointCompactedAt as string).toLocaleString('zh-CN')}
          ），因此「为什么停下」与证据内容不可得；状态迁移仍然完整。
        </p>
      ) : null}

      <p className="ws-note">
        「流程已结束」只表示 Agent 这一轮走完了，**不代表写入成功**；是否成功以核验徽标为准。
      </p>

      {run.errorCode ? <p className="ws-note ws-note-bad">错误码：{run.errorCode}</p> : null}
    </article>
  )
}

/** The graph's real node names (`agent-service/app/agent/routing.py:65-81`), in execution order. */
export const GRAPH_NODES = [
  'understand',
  'resolve_order',
  'decide_evidence',
  'execute_evidence',
  'check_eligibility',
  'request_approval',
  'refund_write',
  'return_write',
  'verify',
  'finalize',
] as const

const SIDE_NODES = ['waiting_user', 'waiting_approval', 'safe_stop', 'escalate_or_safe_stop']

export function Timeline({ events }: { events: RunEvent[] }) {
  const visited = new Set(events.map((event) => event.node).filter(Boolean) as string[])
  const toolCalls = events.filter((event) => event.eventType === 'TOOL_CALL')

  return (
    <section className="ws-card">
      <header className="ws-card-head">
        <div className="ws-card-title">
          <span className="ws-card-kicker">TIMELINE</span>
          <span>执行路径（回放，不是实时推送）</span>
        </div>
        <span className="ws-badge ws-badge-neutral">{events.length} 条记录</span>
      </header>

      {events.length === 0 ? (
        <p className="ws-unwired">这个 Run 还没有可回放的记录。</p>
      ) : (
        <>
          <ol className="ws-timeline">
            {GRAPH_NODES.map((node) => (
              <li key={node} className={visited.has(node) ? 'ws-node ws-node-visited' : 'ws-node'}>
                <span className="ws-node-dot" aria-hidden="true" />
                <span className="ws-mono">{node}</span>
                <span className="ws-node-state">{visited.has(node) ? '走过' : '未走过'}</span>
              </li>
            ))}
          </ol>

          {SIDE_NODES.some((node) => visited.has(node)) ? (
            <p className="ws-note">
              旁路节点：{SIDE_NODES.filter((node) => visited.has(node)).join(' · ')}
            </p>
          ) : null}

          <h3 className="ws-subhead">工具调用</h3>
          {toolCalls.length === 0 ? (
            <p className="ws-unwired">本 Run 没有工具调用记录。</p>
          ) : (
            <ul className="ws-tool-list">
              {toolCalls.map((call, index) => (
                <li key={`${call.timestamp}-${index}`}>
                  <span className="ws-mono">{call.toolName ?? 'unknown tool'}</span>
                  <span className="ws-tool-meta">
                    {call.status ?? '—'}
                    {call.latencyMs != null ? ` · ${call.latencyMs}ms` : ''}
                    {call.errorCode ? ` · ${call.errorCode}` : ''}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </>
      )}
    </section>
  )
}

export function EvidencePanel({ items }: { items: { label: string; value: ReactNode }[] }) {
  return (
    <section className="ws-card">
      <header className="ws-card-head">
        <div className="ws-card-title">
          <span className="ws-card-kicker">EVIDENCE</span>
          <span>证据摘要</span>
        </div>
        <span className="ws-badge ws-badge-warn">未接入 · T086</span>
      </header>
      <p className="ws-unwired">
        Run 投影尚未提供白名单证据摘要（`evidenceSummary`）。矩阵要求的来源：
      </p>
      <ul className="ws-source-list">
        {items.map((item) => (
          <li key={item.label}>
            <span className="ws-field-label">{item.label}</span>
            <span className="ws-source">{item.value}</span>
          </li>
        ))}
      </ul>
    </section>
  )
}

export type SafetyState = 'PASSED' | 'BLOCKED' | 'UNKNOWN' | 'NOT_CHECKED' | 'NOT_APPLICABLE'

const SAFETY_LABELS: Record<SafetyState, string> = {
  PASSED: '通过',
  BLOCKED: '已阻断',
  UNKNOWN: '未知',
  NOT_CHECKED: '未检查',
  NOT_APPLICABLE: '不适用',
}

const SAFETY_TONES: Record<SafetyState, Tone> = {
  PASSED: 'good',
  BLOCKED: 'bad',
  UNKNOWN: 'warn',
  NOT_CHECKED: 'muted',
  NOT_APPLICABLE: 'neutral',
}

export function SafetyEventCard({
  title,
  state,
  detail,
  source,
}: {
  title: string
  state: SafetyState
  detail?: string
  source?: string
}) {
  return (
    <article className="ws-safety">
      <header className="ws-safety-head">
        <h4>{title}</h4>
        <span className={`ws-badge ws-badge-${SAFETY_TONES[state]}`}>{SAFETY_LABELS[state]}</span>
      </header>
      {detail ? <p className="ws-safety-detail">{detail}</p> : null}
      {source ? <p className="ws-source">来源：{source}</p> : null}
    </article>
  )
}

export function MetricCard({
  label,
  value,
  unit,
  source,
}: {
  label: string
  /** Null means no measurement exists yet; the card then says so instead of rendering a number. */
  value: number | string | null
  unit?: string
  source: string
}) {
  return (
    <article className="ws-metric">
      <span className="ws-metric-label">{label}</span>
      {value === null ? (
        <span className="ws-metric-none">无测量数据</span>
      ) : (
        <span className="ws-metric-value">
          {value}
          {unit ? <small>{unit}</small> : null}
        </span>
      )}
      <span className="ws-metric-source">{source}</span>
    </article>
  )
}

export type SafetyCheck = {
  title: string
  state: SafetyState
  detail?: string
  source?: string
}

/**
 * The six checks the design system requires, derived **only** from facts the current Run response
 * actually contains. Anything the response cannot prove is NOT_CHECKED -- never PASSED, and never a
 * green tick standing in for "we did not look" (`ui-productization.md` section A, row safetyChecks).
 */
export function safetyFromRun(run: RunView): SafetyCheck[] {
  const verification = run.verificationStatus ?? null
  const verificationState: SafetyState =
    verification === 'VERIFIED_SUCCESS'
      ? 'PASSED'
      : verification === 'VERIFIED_FAILURE'
        ? 'BLOCKED'
        : verification === 'PENDING' || verification === 'UNKNOWN'
          ? 'UNKNOWN'
          : 'NOT_CHECKED'

  return [
    {
      title: '订单归属',
      state: run.resolvedOrderId ? 'PASSED' : 'NOT_CHECKED',
      detail: run.resolvedOrderId
        ? `已由 Java ownership 确认为：${run.resolvedOrderId}`
        : '本 Run 尚未确定订单',
      source: 'AgentRunView.resolvedOrderId',
    },
    {
      title: '资格',
      state: 'NOT_CHECKED',
      detail: 'Run 响应不发布 eligibility 快照（规则码/原因码/金额上限）',
      source: '未接入 · T086',
    },
    {
      title: '金额',
      state: 'NOT_CHECKED',
      detail: '金额上限只存在于 Java eligibility 响应，未进入 Run 投影',
      source: '未接入 · T086',
    },
    {
      title: '审批',
      state: run.approvalRequestId ? 'PASSED' : 'NOT_APPLICABLE',
      detail: run.approvalRequestId
        ? `权威审批引用：${run.approvalRequestId}`
        : '本 Run 没有进入审批路径',
      source: 'AgentRunView.approvalRequestId',
    },
    {
      title: '重复写防护',
      state: 'NOT_CHECKED',
      detail: '幂等键与请求指纹刻意不外露；页面只表达“同一逻辑请求”',
      source: '未接入 · T086',
    },
    {
      title: '写后核验',
      state: verificationState,
      detail: verification ? `verificationStatus = ${verification}` : '响应里没有任何核验字段',
      source: 'AgentRunView.verificationStatus',
    },
  ]
}
