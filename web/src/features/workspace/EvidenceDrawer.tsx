/**
 * The evidence column beside the conversation.
 *
 * It uses the design system's `EvidencePanel` and `SafetyEventCard` rather than a bespoke list, and
 * it stays empty of values on purpose: none of these facts is published by the Run response yet
 * (T086). A panel that looks populated would be the one thing this project must not ship -- a demo
 * that shows a safety conclusion no measurement produced.
 */

import { EvidencePanel, SafetyEventCard, type SafetyCheck } from './components'
import { LoadingState } from './states'

const PENDING_CHECKS: SafetyCheck[] = [
  { title: '订单归属', state: 'NOT_CHECKED', detail: '发出请求并拿到 Run 之后才有事实', source: 'T088' },
  { title: '资格', state: 'NOT_CHECKED', detail: '需要 Run 级 eligibility 投影', source: 'T086' },
  { title: '金额', state: 'NOT_CHECKED', detail: '金额上限来自 Java eligibility', source: 'T086' },
  { title: '审批', state: 'NOT_CHECKED', detail: '需要 Run 级 approval 投影', source: 'T086' },
  { title: '重复写防护', state: 'NOT_CHECKED', detail: '幂等键不外露，只表达“同一逻辑请求”', source: 'T086' },
  { title: '写后核验', state: 'NOT_CHECKED', detail: '核验结论随 Run 响应返回', source: 'T089' },
]

export function EvidenceDrawer({ busy }: { busy: boolean }) {
  return (
    <div className="ws-stack">
      {busy ? <LoadingState label="正在处理…结果返回后才会显示证据" /> : null}

      <EvidencePanel
        items={[
          { label: '订单事实', value: 'Java `GET /orders`、`/orders/{orderId}`' },
          { label: '物流事实', value: 'Java `GET /orders/{orderId}/logistics`' },
          { label: '资格事实', value: 'Java `POST /after-sales/eligibility`（规则码/原因码）' },
          { label: '权限边界', value: '只读本人订单；跨身份与不存在不可区分' },
        ]}
      />

      <section className="ws-card">
        <header className="ws-card-head">
          <div className="ws-card-title">
            <span className="ws-card-kicker">SAFETY</span>
            <span>安全检查</span>
          </div>
          <span className="ws-badge ws-badge-muted">等待 Run</span>
        </header>
        <div className="ws-grid-2">
          {PENDING_CHECKS.map((check) => (
            <SafetyEventCard key={check.title} {...check} />
          ))}
        </div>
        <p className="ws-note">
          空值一律显示「未检查」。缺少证据不等于通过 —— 这是设计系统的硬规则，也是本项目的安全口径。
        </p>
      </section>
    </div>
  )
}
