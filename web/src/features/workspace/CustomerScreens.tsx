/**
 * Customer Portal screens (`docs/ui/ui.md` Screen 02): my orders, the after-sales request itself
 * (Screen 03 in that document lives in `CustomerWorkspace.tsx`), and progress/result.
 *
 * Every visible value comes from an authoritative endpoint or is labelled as not connected:
 *  - order list / detail / logistics: Java `GET /api/v1/orders`, `/orders/{id}`, `/orders/{id}/logistics`
 *    (a proxy rewrites `/commerce/...` to `/api/v1/...`).
 *  - run status, verification, message: Agent `GET /agent/runs/{runId}` and `/trace`.
 *  - `stopReason`, the unified result projection and the evidence summary are **not** published yet
 *    (T085/T086) and are rendered as unconnected rather than guessed -- see `ui-productization.md`
 *    sections A and E.
 */

import { useCallback, useEffect, useState } from 'react'

import {
  getLogistics,
  getOrder,
  listOrders,
  type ApiFailure,
  type LogisticsSnapshot,
  type OrderDetail,
  type OrderSummary,
} from '../workspace/api'
import { EvidencePanel, RunCard, SafetyEventCard, Timeline, safetyFromRun } from '../workspace/components'
import { EmptyState, ErrorState, LoadingState } from '../workspace/states'
import { useRunData } from '../workspace/useRunData'

function failureTitle(failure: ApiFailure) {
  return `${failure.message}（${failure.errorCode}${failure.status ? ` · HTTP ${failure.status}` : ''}）`
}

export function MyOrders({ token }: { token: string }) {
  const [orders, setOrders] = useState<OrderSummary[]>([])
  const [failure, setFailure] = useState<ApiFailure | null>(null)
  const [loading, setLoading] = useState(false)
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [detail, setDetail] = useState<OrderDetail | null>(null)
  const [logistics, setLogistics] = useState<LogisticsSnapshot | null>(null)
  const [detailFailure, setDetailFailure] = useState<ApiFailure | null>(null)
  const [detailLoading, setDetailLoading] = useState(false)

  const loadOrders = useCallback(async () => {
    // No credential, no request: firing anyway would turn "not authenticated" into a red 401 banner
    // and would also tell the backend about a caller that never identified itself.
    if (!token.trim()) return
    setLoading(true)
    setFailure(null)
    const result = await listOrders(token)
    if (result.ok) {
      setOrders(result.data)
    } else {
      setOrders([])
      setFailure(result)
    }
    setLoading(false)
  }, [token])

  useEffect(() => {
    if (token.trim()) void loadOrders()
  }, [loadOrders, token])

  const openOrder = useCallback(
    async (orderId: string) => {
      setSelectedId(orderId)
      setDetail(null)
      setLogistics(null)
      setDetailFailure(null)
      setDetailLoading(true)

      const [orderResult, logisticsResult] = await Promise.all([
        getOrder(orderId, token),
        getLogistics(orderId, token),
      ])

      if (orderResult.ok) setDetail(orderResult.data)
      else setDetailFailure(orderResult)
      if (logisticsResult.ok) setLogistics(logisticsResult.data)

      setDetailLoading(false)
    },
    [token],
  )

  const configured = token.trim().length > 0

  return (
    <div className="ws-columns">
      <section className="ws-card">
        <header className="ws-card-head">
          <div className="ws-card-title">
            <span className="ws-card-kicker">ORDERS</span>
            <span>我的订单</span>
          </div>
          <button
            type="button"
            className="ws-button"
            onClick={() => void loadOrders()}
            disabled={!configured}
          >
            刷新
          </button>
        </header>

        {!configured ? (
          <EmptyState
            title="还没有配置访问凭证"
            hint="打开左侧「身份与配置」粘贴凭证。没有凭证时本页不发任何请求 —— 未认证与「没有订单」是两件事。"
          />
        ) : null}
        {configured && loading ? <LoadingState label="正在读取本人订单…" /> : null}
        {configured && failure ? <ErrorState title={failureTitle(failure)} /> : null}
        {configured && !loading && !failure && orders.length === 0 ? (
          <EmptyState title="当前身份没有订单" hint="换一个身份或先用 fixture 导入演示数据。" />
        ) : null}

        {configured && orders.length > 0 ? (
          <table className="ws-table">
            <thead>
              <tr>
                <th>订单号</th>
                <th>商品摘要</th>
                <th>状态</th>
                <th>创建时间</th>
              </tr>
            </thead>
            <tbody>
              {orders.map((order) => (
                <tr
                  key={order.orderId}
                  className={
                    order.orderId === selectedId
                      ? 'ws-row-selectable ws-row-selected'
                      : 'ws-row-selectable'
                  }
                  onClick={() => void openOrder(order.orderId)}
                >
                  <td className="ws-mono">{order.orderId}</td>
                  <td>{order.productSummary}</td>
                  <td>{order.status}</td>
                  <td>{new Date(order.createdAt).toLocaleString('zh-CN')}</td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : null}
      </section>

      <section className="ws-stack">
        {detailLoading ? <LoadingState label="正在读取订单详情与物流…" /> : null}
        {detailFailure ? <ErrorState title={failureTitle(detailFailure)} /> : null}

        {detail ? (
          <article className="ws-card">
            <header className="ws-card-head">
              <div className="ws-card-title">
                <span className="ws-card-kicker">DETAIL</span>
                <span className="ws-mono">{detail.orderId}</span>
              </div>
              <span className="ws-badge ws-badge-neutral">{detail.status}</span>
            </header>
            <div className="ws-field-grid">
              <div className="ws-field">
                <span className="ws-field-label">金额</span>
                <span className="ws-field-value">
                  {detail.totalAmount} {detail.currency}
                </span>
              </div>
              <div className="ws-field">
                <span className="ws-field-label">售后状态</span>
                <span className="ws-field-value">{detail.afterSalesStatus ?? '尚无售后动作'}</span>
              </div>
            </div>
            {detail.items?.length ? (
              <ul className="ws-source-list">
                {detail.items.map((item) => (
                  <li key={item.productName}>
                    <span className="ws-field-value">{item.productName}</span>
                    <span className="ws-source">{item.productCategory}</span>
                  </li>
                ))}
              </ul>
            ) : null}
          </article>
        ) : (
          <EmptyState title="选择一笔订单" hint="左侧点一行即可加载详情、金额与物流事实。" />
        )}

        {logistics ? (
          <article className="ws-card">
            <header className="ws-card-head">
              <div className="ws-card-title">
                <span className="ws-card-kicker">LOGISTICS</span>
                <span>物流事实</span>
              </div>
              <span className="ws-badge ws-badge-neutral">{logistics.status}</span>
            </header>
            <div className="ws-field-grid">
              <div className="ws-field">
                <span className="ws-field-label">是否签收</span>
                <span className="ws-field-value">{logistics.signed ? '已签收' : '未签收'}</span>
              </div>
              <div className="ws-field">
                <span className="ws-field-label">停滞时长</span>
                <span className="ws-field-value">
                  {logistics.stalledHours == null ? '不适用（已签收或缺少权威事件）' : `${logistics.stalledHours} 小时`}
                </span>
              </div>
              <div className="ws-field">
                <span className="ws-field-label">最近有效事件</span>
                <span className="ws-field-value">
                  {logistics.lastMeaningfulEventAt
                    ? new Date(logistics.lastMeaningfulEventAt).toLocaleString('zh-CN')
                    : '未获取'}
                </span>
              </div>
            </div>
            <p className="ws-note">
              来源：Java `GET /orders/{'{orderId}'}/logistics`。这是**当前查询**的结果，不冒充本次
              Run 内已收集的快照；本次快照要等 T086 的证据投影。
            </p>
          </article>
        ) : null}
      </section>
    </div>
  )
}

export function ServiceProgress({
  token,
  runId,
  onRunIdChange,
}: {
  token: string
  runId: string
  onRunIdChange: (runId: string) => void
}) {
  // Keep the input in step with the shell's run id without a setState-in-effect round trip.
  const [sync, setSync] = useState({ runId, draft: runId })
  if (sync.runId !== runId) setSync({ runId, draft: runId })
  const draft = sync.draft
  const { run, events, failure, loading, reload } = useRunData(runId, token)

  return (
    <div className="ws-stack">
      <div className="ws-toolbar">
        <input
          value={draft}
          placeholder="粘贴 Run ID（本项目没有“列出我的 Run”的端点，见 T084 §D）"
          onChange={(event) => setSync({ runId, draft: event.target.value })}
        />
        <button type="button" className="ws-button ws-button-primary" onClick={() => onRunIdChange(draft)}>
          加载
        </button>
        <button type="button" className="ws-button" onClick={reload} disabled={!runId.trim()}>
          重新读取
        </button>
      </div>

      {loading ? <LoadingState label="正在读取这个 Run…" /> : null}
      {failure ? <ErrorState title={failureTitle(failure)} hint="无权限与不存在在后端刻意不可区分。" /> : null}

      {!runId.trim() ? (
        <EmptyState
          title="还没有选定 Run"
          hint="先在「发起售后」里发一句话，页面会把 Run ID 带到这一屏；或直接粘贴一个你拥有的 Run ID。"
        />
      ) : null}

      {run ? (
        <div className="ws-columns">
          <div className="ws-stack">
            <RunCard run={run} />
            <Timeline events={events} />
          </div>
          <div className="ws-stack">
            <section className="ws-card">
              <header className="ws-card-head">
                <div className="ws-card-title">
                  <span className="ws-card-kicker">RESULT</span>
                  <span>结果与停止原因</span>
                </div>
                <span className="ws-badge ws-badge-warn">未接入 · T085</span>
              </header>
              <p className="ws-unwired">
                统一结果投影（动作类型 / 业务资源 / 确认方式）与 `stopReason` 尚未在 Run 响应里发布，
                因此这里不显示“为什么停下”的结论，也不把 `errorCode` 当原因。
              </p>
              <p className="ws-note">
                `SAFE_STOP` 的原因落在 `agent.agent_checkpoints.reason_code`，需要 T085 把它提升到
                Run 视图；回收后必须显示“不可得”。
              </p>
            </section>

            <section className="ws-card">
              <header className="ws-card-head">
                <div className="ws-card-title">
                  <span className="ws-card-kicker">SAFETY</span>
                  <span>安全检查</span>
                </div>
              </header>
              <div className="ws-grid-2">
                {safetyFromRun(run).map((check) => (
                  <SafetyEventCard key={check.title} {...check} />
                ))}
              </div>
            </section>

            <EvidencePanel
              items={[
                { label: '订单事实', value: 'Java 本人订单/详情（本次 Run 的候选快照待 T086）' },
                { label: '物流事实', value: '本次已收集的 logs 证据（`evidence.data` 不外露）' },
                { label: '资格事实', value: 'Java eligibility 规则码与原因码' },
              ]}
            />
          </div>
        </div>
      ) : null}
    </div>
  )
}
