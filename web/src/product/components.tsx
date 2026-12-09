/**
 * Console 共享组件（`ui/console-ia.md` 第 7 节）+ 视觉原语。
 *
 * 三条约束落在实现里：
 * 1. 状态**始终带图标与文字**，不靠颜色单独表达；
 * 2. 契约里没有字段时渲染 `MissingNote`（写明由哪个任务提供），不填示例值；
 * 3. 版式对照 `ui/references/workspace.png`：编号圆点 + 竖直连线 + 多列事实；右栏分段卡 + 箭头。
 */

import type { ReactNode } from 'react'

import type { GroupedTrace } from './traceGroups'
import { NODE_ZH } from './traceGroups'

type Tone = 'verified' | 'waiting' | 'failure' | 'neutral' | 'info'

/* ============================ 图标（单一线性图标集） ============================ */

export type IconName =
  | 'dashboard'
  | 'replay'
  | 'case'
  | 'approval'
  | 'shield'
  | 'chart'
  | 'portal'
  | 'play'
  | 'evidence'
  | 'scale'
  | 'gear'
  | 'check'
  | 'clock'
  | 'alert'
  | 'box'
  | 'truck'

const PATHS: Record<IconName, ReactNode> = {
  dashboard: <path d="M2.5 9.5L9 3.5l6.5 6M4.5 8.6V15h9V8.6" />,
  replay: (
    <>
      <path d="M3 9a6 6 0 1 0 2-4.5" />
      <path d="M3 3v3h3" />
      <path d="M8 6.8l3.4 2.2L8 11.2z" />
    </>
  ),
  case: <path d="M3 5.5h10v8H3zM6.5 5.5V4h3v1.5" />,
  approval: (
    <>
      <circle cx="7" cy="6" r="2.4" />
      <path d="M3 14c0-2.2 1.8-3.6 4-3.6 1 0 1.9.3 2.6.8M11.4 10.6l1.6 1.6 2.6-3" />
    </>
  ),
  shield: <path d="M9 2.6l5 1.7v4.2c0 2.9-2 5.1-5 6.2-3-1.1-5-3.3-5-6.2V4.3z" />,
  chart: <path d="M3 15V9m4 6V5m4 10v-4m4 4V7" />,
  portal: (
    <>
      <circle cx="9" cy="6" r="2.4" />
      <path d="M3.6 15c0-2.6 2.4-4.2 5.4-4.2S14.4 12.4 14.4 15" />
    </>
  ),
  play: <path d="M6 4l8 5-8 5z" />,
  evidence: <path d="M4 3.5h7l3 3V15H4zM10.6 3.4V6.6h3.3" />,
  scale: <path d="M9 3v11M5 14h8M4 7l5-2 5 2M4 7l-1.4 3.4h2.8zM14 7l-1.4 3.4h2.8z" />,
  gear: (
    <>
      <circle cx="9" cy="9" r="2.3" />
      <path d="M9 2.6v1.6M9 13.8v1.6M2.6 9h1.6M13.8 9h1.6M4.5 4.5l1.1 1.1M12.4 12.4l1.1 1.1M13.5 4.5l-1.1 1.1M5.6 12.4l-1.1 1.1" />
    </>
  ),
  check: <path d="M3.5 9.5l3.4 3.4L14.5 5.4" />,
  clock: (
    <>
      <circle cx="9" cy="9" r="6" />
      <path d="M9 5.4V9l2.6 1.8" />
    </>
  ),
  alert: (
    <>
      <circle cx="9" cy="9" r="6" />
      <path d="M6.4 6.4l5.2 5.2M11.6 6.4l-5.2 5.2" />
    </>
  ),
  box: <path d="M2.8 6.4L9 3l6.2 3.4v5.2L9 15l-6.2-3.4zM2.8 6.4L9 9.8l6.2-3.4M9 9.8V15" />,
  truck: (
    <>
      <path d="M2 11.5V6h7v5.5zM9 8h3l2 2.2v1.3H9z" />
      <circle cx="4.6" cy="13" r="1.3" />
      <circle cx="11.6" cy="13" r="1.3" />
    </>
  ),
}

export function Icon({ name, size = 18 }: { name: IconName; size?: number }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 18 18"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.5"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      {PATHS[name]}
    </svg>
  )
}

/* ============================ 状态徽标 ============================ */

function BadgeIcon({ tone }: { tone: Tone }) {
  if (tone === 'verified') return <Icon name="check" size={13} />
  if (tone === 'waiting') return <Icon name="clock" size={13} />
  if (tone === 'failure') return <Icon name="alert" size={13} />
  return <Icon name="shield" size={13} />
}

/**
 * 状态徽标。
 *
 * COMPLETED 不给绿色：`design-system.md` 规定「COMPLETED 只说明 Run 结束」，
 * 只有 `verificationStatus === 'VERIFIED_SUCCESS'` 才是被权威核验过的成功。
 */
export function StatusBadge({
  status,
  verificationStatus,
}: {
  status: string
  verificationStatus?: string | null
}) {
  const table: Record<string, { tone: Tone; label: string }> = {
    RUNNING: { tone: 'info', label: '处理中' },
    WAITING_USER: { tone: 'waiting', label: '等待你补充信息' },
    WAITING_APPROVAL: { tone: 'waiting', label: '等待人工审核' },
    ESCALATED: { tone: 'neutral', label: '已转人工' },
    SAFE_STOP: { tone: 'neutral', label: '因安全边界停止' },
    FAILED: { tone: 'failure', label: '执行失败' },
  }
  const entry =
    table[status] ??
    (status === 'COMPLETED'
      ? verificationStatus === 'VERIFIED_SUCCESS'
        ? { tone: 'verified' as Tone, label: '执行结束 · 已核验成功' }
        : { tone: 'neutral' as Tone, label: '执行结束 · 未经核验' }
      : { tone: 'neutral' as Tone, label: `未知状态 ${status}` })

  return (
    <span className={`badge badge-${entry.tone}`}>
      <BadgeIcon tone={entry.tone} />
      {entry.label}
    </span>
  )
}

/* ============================ 容器 ============================ */

export function Card({
  kicker,
  title,
  icon,
  extra,
  children,
}: {
  kicker?: string
  title?: ReactNode
  icon?: IconName
  extra?: ReactNode
  children: ReactNode
}) {
  return (
    <section className="card">
      {(title || extra || kicker) && (
        <header className="card-head">
          {icon && (
            <span className="card-icon">
              <Icon name={icon} size={15} />
            </span>
          )}
          <span>
            {kicker && <div className="card-kicker">{kicker}</div>}
            {title && <div className="card-title">{title}</div>}
          </span>
          {extra && <span style={{ marginLeft: 'auto' }}>{extra}</span>}
        </header>
      )}
      {children}
    </section>
  )
}

/** 右栏分段卡：图标 + 标题，配合 `RailArrow` 表示推理顺序。 */
export function RailCard({
  icon,
  title,
  extra,
  children,
}: {
  icon: IconName
  title: string
  extra?: ReactNode
  children: ReactNode
}) {
  return (
    <section className="rail-card">
      <header className="rail-head">
        <span className="card-icon">
          <Icon name={icon} size={15} />
        </span>
        <span className="rail-title">{title}</span>
        {extra && <span style={{ marginLeft: 'auto' }}>{extra}</span>}
      </header>
      {children}
    </section>
  )
}

export function RailArrow() {
  return (
    <div className="rail-arrow" aria-hidden="true">
      ↓
    </div>
  )
}

export function VerificationBar({
  status,
  resourceId,
  finalMessage,
  compactedAt,
}: {
  status?: string | null
  resourceId?: string | null
  finalMessage?: string | null
  compactedAt?: string | null
}) {
  const tone: Tone =
    status === 'VERIFIED_SUCCESS'
      ? 'verified'
      : status === 'VERIFIED_FAILURE'
        ? 'failure'
        : status === 'UNKNOWN'
          ? 'waiting'
          : 'neutral'
  const zh: Record<string, string> = {
    NOT_RUN: '未开始核验',
    PENDING: '核验进行中',
    VERIFIED_SUCCESS: '权威回读确认成功',
    VERIFIED_FAILURE: '权威回读确认未通过',
    UNKNOWN: '结果未知，尚不能确认',
  }
  return (
    <div className="verification-bar">
      <span className="vb-icon">
        <Icon
          name={tone === 'verified' ? 'check' : tone === 'waiting' ? 'clock' : 'shield'}
          size={18}
        />
      </span>
      <div className="vb-body">
        <div className="vb-title">
          结果验证{' '}
          <span className={`badge badge-${tone}`}>
            {status ?? '未记录'} · {status ? (zh[status] ?? '未知枚举') : '契约未返回'}
          </span>
        </div>
        <div className="muted">{finalMessage ?? '终态说明未记录。'}</div>
      </div>
      <div className="vb-side">
        <span>
          已核验资源：
          {resourceId ? <span className="mono">{resourceId}</span> : '无（仅核验成功时才有值）'}
        </span>
        <span>payload 回收：{compactedAt ?? '未回收'}</span>
      </div>
    </div>
  )
}

/** 契约里还没有这个字段时的唯一合法渲染方式：说清事实 + 指向任务。 */
export function MissingNote({ children }: { children: ReactNode }) {
  return <p className="note">未接入：{children}</p>
}

export function KeyValue({ rows }: { rows: { label: string; value: ReactNode }[] }) {
  return (
    <dl className="kv">
      {rows.map((row) => (
        <div key={row.label} style={{ display: 'contents' }}>
          <dt>{row.label}</dt>
          <dd>{row.value}</dd>
        </div>
      ))}
    </dl>
  )
}

/* ============================ 判断轨 ============================ */

type RunEventLike = {
  node?: string | null
  toolName?: string | null
  status?: string | null
  errorCode?: string | null
  latencyMs?: number | null
  summary?: string | null
  timestamp: string
}

function clock(timestamp: string): string {
  const parsed = new Date(timestamp)
  return Number.isNaN(parsed.getTime()) ? timestamp : parsed.toLocaleTimeString('zh-CN', { hour12: false })
}

function nodeLabel(node: string | null | undefined): string {
  if (!node) return '未记录节点'
  return NODE_ZH[node] ?? `未识别节点 ${node}`
}

function NodeFields({ event }: { event: RunEventLike }) {
  return (
    <div className="tl-detail">
      {event.toolName && (
        <div className="tl-field">
          <span>Tool</span>
          <span className="code">{event.toolName}</span>
        </div>
      )}
      {event.status && (
        <div className="tl-field">
          <span>Status</span>
          <span>{event.status}</span>
        </div>
      )}
      {typeof event.latencyMs === 'number' && (
        <div className="tl-field">
          <span>耗时</span>
          <span>{event.latencyMs} ms</span>
        </div>
      )}
      {event.errorCode && (
        <div className="tl-field">
          <span>错误码</span>
          <span className="badge badge-failure">{event.errorCode}</span>
        </div>
      )}
      {event.summary && (
        <div className="tl-field">
          <span>摘要</span>
          <span>{event.summary}</span>
        </div>
      )}
      <div className="tl-field">
        <span>时间</span>
        <span className="muted">{clock(event.timestamp)}</span>
      </div>
    </div>
  )
}

/**
 * 判断轨：七个展示分组 + 分支行。
 * 没有事件的分组显示「本次未经过」，不标完成、不打勾（pages.md:52）。
 */
export function Timeline({ grouped }: { grouped: GroupedTrace }) {
  const nodes: { key: string; label: string; events: RunEventLike[]; branch?: boolean }[] = [
    ...grouped.groups.map((group) => ({
      key: group.id,
      label: `${group.en} / ${group.zh}`,
      events: group.events,
    })),
    ...(grouped.branches.length
      ? [
          {
            key: 'branches',
            label: 'Branch & Terminal / 分支与终态',
            events: grouped.branches,
            branch: true,
          },
        ]
      : []),
    ...(grouped.other.length
      ? [{ key: 'other', label: 'Unmapped / 未识别节点', events: grouped.other, branch: true }]
      : []),
  ]

  return (
    <div className="timeline">
      {nodes.map((node, index) => {
        const done = node.events.length > 0
        const failed = node.events.some((event) => Boolean(event.errorCode))
        const waiting = node.events.some(
          (event) => event.node === 'waiting_approval' || event.node === 'request_approval',
        )
        const dotClass = !done ? '' : failed ? '' : waiting ? 'tl-dot-active' : 'tl-dot-done'
        return (
          <div className="tl-node" key={node.key}>
            <span className={`tl-dot ${dotClass}`}>{node.branch ? '◆' : index + 1}</span>
            <div className="tl-body">
              <div className="tl-head">
                <span className="tl-title">{node.label}</span>
                {!done && <span className="badge badge-neutral">本次未经过 · 不适用</span>}
                {done && failed && <span className="badge badge-failure">有错误码</span>}
                {done && !failed && waiting && <span className="badge badge-waiting">等待人工</span>}
                {done && !failed && !waiting && <span className="badge badge-verified">已发生</span>}
                <span className="tl-sub" style={{ marginLeft: 'auto' }}>
                  {done ? `${node.events.length} 条事件` : ''}
                </span>
              </div>
              {done ? (
                node.events.map((event) => (
                  <div key={`${event.timestamp}-${event.node ?? ''}-${event.toolName ?? ''}`}>
                    <p className="tl-empty" style={{ marginBottom: 0 }}>
                      {nodeLabel(event.node)}
                    </p>
                    <NodeFields event={event} />
                  </div>
                ))
              ) : (
                <p className="tl-empty">这条 Run 没有经过该分组；没有发生的事不会在这里出现。</p>
              )}
            </div>
          </div>
        )
      })}
    </div>
  )
}

/** 左栏 Run 卡：跨 Run 队列需要 T098；当前只渲染本次深链指向的这一条。 */
export function RunCard({
  runId,
  status,
  intent,
  active,
  onClick,
}: {
  runId: string
  status: string
  intent?: string | null
  active?: boolean
  onClick?: () => void
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      style={{
        display: 'flex',
        flexDirection: 'column',
        alignItems: 'flex-start',
        gap: 6,
        width: '100%',
        textAlign: 'left',
        padding: 12,
        borderRadius: 'var(--r-btn)',
        border: `1px solid ${active ? 'var(--primary)' : 'var(--border)'}`,
        background: active ? 'var(--primary-tint)' : 'var(--surface)',
        cursor: 'pointer',
      }}
    >
      <span className="mono" style={{ fontSize: 11, color: 'var(--muted)' }}>
        {runId}
      </span>
      <StatusBadge status={status} />
      <span className="muted" style={{ fontSize: 12 }}>
        {intent ?? '意图未记录'}
      </span>
    </button>
  )
}

/** 证据面板：字段由 T086 投影提供，当前显示未接入，不摆假证据。 */
export function EvidencePanel() {
  return (
    <RailCard icon="evidence" title="Evidence / 证据">
      <MissingNote>T086 的白名单证据投影（事实 / 来源 / 观测时间 / 历史或当前）。</MissingNote>
    </RailCard>
  )
}

/** 安全事件卡：用于 Safety Center（T109），此处先作为共享组件占位。 */
export function SafetyEventCard() {
  return (
    <Card icon="shield" kicker="SAFETY" title="失败与恢复">
      <MissingNote>T085 的 stopReason 与 T092 的结构化恢复事件。</MissingNote>
    </Card>
  )
}

/** 指标卡：用于 Mission Center / Enterprise Dashboard，依赖 T098 的运营只读口径。 */
export function MetricCard({ label, hint }: { label: string; hint: string }) {
  return (
    <Card icon="chart">
      <div className="card-kicker">{label}</div>
      <div style={{ fontSize: 28, lineHeight: '36px', fontWeight: 600 }}>—</div>
      <div className="muted">{hint}</div>
    </Card>
  )
}
