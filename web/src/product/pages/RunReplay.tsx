/**
 * Run Replay（P03，T106）—— Console 的核心页。
 *
 * 页面只说三件真事：
 * 1. 这条 Run 现在是什么状态、走到了哪一步（`GET /agent/runs/{id}`）；
 * 2. 它实际发生了什么（`GET /agent/runs/{id}/trace`，七组展示分组 + 分支行）；
 * 3. 结果被权威确认到了什么程度（`verificationStatus` / `verifiedRefundRequestId`）。
 *
 * 边界账（Boundary Ledger）刻意只显示**后端已给的事实**：订单金额来自 Java 订单详情；
 * 审批阈值与规则码尚未投影（T086），因此写"未接入"，绝不用示例值代替 —— 这是本页与原型的最大区别。
 *
 * "正在读取" 是**推导**出来的（当前 runId 还没有对应结果），不是在 effect 里同步 setState。
 */

import { useCallback, useEffect, useMemo, useState } from 'react'
import type { ReactNode } from 'react'

import { getLogistics, getOrder, getRun, getRunTrace } from '../api'
import type { ApiFailure, LogisticsSnapshot, OrderDetail } from '../api'
import {
  Card,
  Icon,
  KeyValue,
  MissingNote,
  RailArrow,
  RailCard,
  RunCard,
  StatusBadge,
  Timeline,
  VerificationBar,
} from '../components'
import { groupTrace } from '../traceGroups'
import type { RunEvent, RunView } from '../types'

type Loaded = {
  run: RunView
  events: RunEvent[]
  order: OrderDetail | null
  logistics: LogisticsSnapshot | null
  runFailure: ApiFailure | null
  traceFailure: ApiFailure | null
  orderFailure: ApiFailure | null
}

/** 判定只来自后端事实；阈值与 approval_required 未投影时不下数值结论。 */
function boundaryVerdict(run: RunView): { node: ReactNode; note: ReactNode } {
  const approvalPending = run.status === 'WAITING_APPROVAL' || Boolean(run.approvalRequestId)
  if (approvalPending) {
    return {
      node: <span className="badge badge-waiting">已暂停 · 等待人工审批</span>,
      note: (
        <>
          后端已因业务规则要求人工审批而暂停资金动作。<strong>审批阈值与规则码尚未投影（T086）</strong>
          ，拿到来源之前这里不显示「¥X ≥ ¥阈值」这类比较。
        </>
      ),
    }
  }
  if (run.status === 'SAFE_STOP' || run.status === 'FAILED') {
    return {
      node: <span className="badge badge-neutral">未进入资金写入 · 已停止</span>,
      note: <>停止原因（stopReason）目前只写在 checkpoint 里，运行视图尚未投影（T085）；此处不推测原因。</>,
    }
  }
  if (run.verificationStatus === 'VERIFIED_SUCCESS') {
    return {
      node: <span className="badge badge-verified">未进入人工审批 · 已执行并核验成功</span>,
      note: (
        <>
          「未进入人工审批」是事实（没有 approvalRequestId）；「未越界」需要
          <code> eligibility.approvalRequired</code> 投影才能断言（T086），本页不替后端下这个结论。
        </>
      ),
    }
  }
  return {
    node: <span className="badge badge-neutral">未进入人工审批 · 结果未确立</span>,
    note: <>尚未获得权威核验结论；「执行结束」不等于「写入成功」。</>,
  }
}

export function RunReplay({ runId, token }: { runId: string; token: string }) {
  const [loaded, setLoaded] = useState<Loaded | null>(null)
  const [reloadKey, setReloadKey] = useState(0)
  const [manualReload, setManualReload] = useState(false)

  const reload = useCallback(() => {
    setManualReload(true)
    setReloadKey((value) => value + 1)
  }, [])

  useEffect(() => {
    let cancelled = false

    void (async () => {
      const runResult = await getRun(runId, token)
      if (cancelled) return

      if (!runResult.ok) {
        setLoaded({
          run: { runId, status: 'UNKNOWN' },
          events: [],
          order: null,
          logistics: null,
          runFailure: runResult,
          traceFailure: null,
          orderFailure: null,
        })
        setManualReload(false)
        return
      }

      const [traceResult, orderResult] = await Promise.all([
        getRunTrace(runId, token),
        runResult.data.resolvedOrderId
          ? getOrder(runResult.data.resolvedOrderId, token)
          : Promise.resolve(null),
      ])
      if (cancelled) return

      const logisticsResult =
        orderResult && orderResult.ok ? await getLogistics(orderResult.data.orderId, token) : null
      if (cancelled) return

      setLoaded({
        run: runResult.data,
        events: traceResult.ok ? traceResult.data : [],
        order: orderResult && orderResult.ok ? orderResult.data : null,
        logistics: logisticsResult && logisticsResult.ok ? logisticsResult.data : null,
        runFailure: null,
        traceFailure: traceResult.ok ? null : traceResult,
        orderFailure: orderResult && !orderResult.ok ? orderResult : null,
      })
      setManualReload(false)
    })()

    return () => {
      cancelled = true
    }
  }, [runId, token, reloadKey])

  const grouped = useMemo(() => groupTrace(loaded?.events ?? []), [loaded?.events])
  const isReading = loaded === null || loaded.run.runId !== runId || manualReload

  if (!loaded) {
    return (
      <Card icon="replay" kicker="RUN" title="正在读取…">
        <p className="muted">请求已发出；在拿到结果之前不显示任何结论。</p>
      </Card>
    )
  }

  if (loaded.runFailure) {
    return (
      <Card icon="alert" kicker="RUN" title="无法读取这条 Run">
        <p className="note note-failure">
          {loaded.runFailure.status} {loaded.runFailure.errorCode}：{loaded.runFailure.message}
        </p>
        <div className="row" style={{ marginTop: 12 }}>
          <button type="button" className="btn" onClick={reload}>
            重新读取
          </button>
        </div>
      </Card>
    )
  }

  const { run, order, logistics } = loaded
  const verdict = boundaryVerdict(run)

  return (
    <>
      {/* Run 头部：一行放满运行元数据（对照 workspace.png 的 RUN 行） */}
      <section className="card">
        <div className="row" style={{ marginBottom: 10 }}>
          <span className="card-kicker">AGENT RUN</span>
          <StatusBadge status={run.status} verificationStatus={run.verificationStatus} />
          <span className="muted">{run.intent ?? '意图未记录'}</span>
          <span className="row" style={{ marginLeft: 'auto' }}>
            <button
              type="button"
              className="btn btn-sm"
              onClick={() => void navigator.clipboard?.writeText(run.runId)}
            >
              复制 runId
            </button>
            <button type="button" className="btn btn-sm" onClick={reload} disabled={isReading}>
              {isReading ? '读取中…' : '重新读取'}
            </button>
          </span>
        </div>
        <div className="meta-row">
          <div className="meta-item">
            <span>runId</span>
            <span className="mono">{run.runId}</span>
          </div>
          <div className="meta-item">
            <span>订单归属</span>
            <span className="mono">{run.resolvedOrderId ?? '未定位'}</span>
          </div>
          <div className="meta-item">
            <span>金额</span>
            <span className="mono">
              {order ? `${order.currency} ${order.totalAmount}` : '未获取'}
            </span>
          </div>
          <div className="meta-item">
            <span>当前节点</span>
            <span className="mono">{run.currentNode ?? '未记录'}</span>
          </div>
          <div className="meta-item">
            <span>步数</span>
            <span>{run.stepCount ?? 0} 步</span>
          </div>
          <div className="meta-item">
            <span>version</span>
            <span className="mono">{run.version ?? '未记录'}</span>
          </div>
        </div>
      </section>

      {/* 边界账：Console 的差异化能力，同一组件两态 */}
      <Card
        icon="scale"
        kicker="BOUNDARY"
        title="边界账"
        extra={<span className="badge badge-neutral">同一组件两态</span>}
      >
        <KeyValue
          rows={[
            {
              label: '订单金额',
              value: order ? (
                <span className="mono">
                  {order.currency} {order.totalAmount}
                </span>
              ) : (
                <span className="muted">未获取（订单详情未读到）</span>
              ),
            },
            {
              label: '审批阈值',
              value: <span className="muted">未接入（需 approval_threshold 随契约同批发布）</span>,
            },
            { label: '规则码 / 版本', value: <span className="muted">未接入（T086 投影）</span> },
            { label: '本次判定', value: verdict.node },
          ]}
        />
        <p className="note">{verdict.note}</p>
      </Card>

      <div className="cols">
        <Card icon="case" kicker="QUEUE" title="Runs">
          <RunCard runId={run.runId} status={run.status} intent={run.intent} active />
          <MissingNote>
            跨 Run 队列与筛选需要 T098 的运营只读列表（<code>GET /agent/operations/runs</code>
            ）。当前只有本次深链指向的这一条。
          </MissingNote>
        </Card>

        <Card icon="replay" kicker="JUDGMENT TRACE" title="判断轨">
          <p className="muted" style={{ marginTop: 0, fontSize: 12 }}>
            七个分组是<strong>展示分组</strong>，不代表 Agent 走固定七步；没有经过的分组标「本次未经过」。
          </p>
          {loaded.traceFailure ? (
            <p className="note note-failure">
              {loaded.traceFailure.status} {loaded.traceFailure.errorCode}：
              {loaded.traceFailure.message}（Run 状态仍可读，上面的事实不受影响。）
            </p>
          ) : (
            <Timeline grouped={grouped} />
          )}
        </Card>

        <div className="rail">
          <RailCard icon="evidence" title="Evidence / 证据">
            {order ? (
              <KeyValue
                rows={[
                  { label: '订单', value: <span className="mono">{order.orderId}</span> },
                  { label: '订单状态', value: order.status },
                  { label: '售后状态', value: order.afterSalesStatus ?? '未记录' },
                  {
                    label: '商品',
                    value: order.items?.length
                      ? order.items.map((item) => item.productName).join('、')
                      : '未记录',
                  },
                ]}
              />
            ) : (
              <p className="muted" style={{ margin: 0 }}>
                {loaded.orderFailure
                  ? `${loaded.orderFailure.status} ${loaded.orderFailure.errorCode}：${loaded.orderFailure.message}`
                  : '尚未定位到订单。'}
              </p>
            )}

            <div style={{ height: 10 }} />

            {logistics ? (
              <KeyValue
                rows={[
                  { label: '物流', value: logistics.status },
                  { label: '已签收', value: logistics.signed ? '是' : '否' },
                  {
                    label: '停滞',
                    value:
                      typeof logistics.stalledHours === 'number'
                        ? `${logistics.stalledHours} 小时（Java 计算）`
                        : '无法判定',
                  },
                ]}
              />
            ) : (
              <p className="muted" style={{ margin: 0 }}>
                未获取物流快照。
              </p>
            )}

            <MissingNote>T086 的白名单证据投影（来源 / 观测时间 / 历史或当前）。</MissingNote>
          </RailCard>

          <RailArrow />

          <RailCard icon="scale" title="Rule / 业务规则">
            <MissingNote>
              T086 的规则引用：<code>ruleCode</code> / <code>ruleVersion</code> / 阈值与原因码。
              当前 Run 视图不返回这些字段。
            </MissingNote>
          </RailCard>

          <RailArrow />

          <RailCard icon="gear" title="Decision / 决策">
            <MissingNote>
              T086 投影：Agent 提议动作与 Java 资格结论必须分开显示；前端不重算资格。
            </MissingNote>
          </RailCard>

          <RailArrow />

          <RailCard icon="shield" title="Action Boundary / 执行边界">
            <div className="row">{verdict.node}</div>
            <p className="muted" style={{ margin: '8px 0 0', fontSize: 12 }}>
              明细见上方「边界账」。
            </p>
          </RailCard>

          <RailArrow />

          <RailCard icon="check" title="Verification / 结果验证">
            <KeyValue
              rows={[
                {
                  label: '核验状态',
                  value: <span className="mono">{run.verificationStatus ?? '未记录'}</span>,
                },
                {
                  label: '已核验资源',
                  value: run.verifiedRefundRequestId ? (
                    <span className="mono">{run.verifiedRefundRequestId}</span>
                  ) : (
                    <span className="muted">无</span>
                  ),
                },
              ]}
            />
            <p className="muted" style={{ margin: '8px 0 0', fontSize: 12 }}>
              确认强度（读回核验 vs 写响应确认）由 T085 投影。
            </p>
          </RailCard>
        </div>
      </div>

      <VerificationBar
        status={run.verificationStatus}
        resourceId={run.verifiedRefundRequestId}
        finalMessage={run.finalMessage}
        compactedAt={run.checkpointCompactedAt}
      />

      <p className="muted" style={{ fontSize: 12, margin: 0 }}>
        <Icon name="shield" size={13} /> 「退款申请已创建」不等于「已到账」；「工单响应确认」不等于独立回读核验。
      </p>
    </>
  )
}
