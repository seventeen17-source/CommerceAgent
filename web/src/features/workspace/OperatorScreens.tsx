/**
 * Operator screens (`docs/ui/ui.md` Screens 03–05): Mission Center, Run Replay, Safety Center.
 *
 * All three work from a **known run id**. There is no "list runs" endpoint and cross-owner reads are
 * refused by design (`ui-productization.md` section D), so a selector is honest about that instead of
 * pretending to browse a queue. Where a field does not exist yet it is labelled unconnected; where an
 * aggregate has never been measured, `MetricCard` refuses to render a number.
 */

import { useState } from 'react'

import { EvidencePanel, MetricCard, RunCard, SafetyEventCard, Timeline, safetyFromRun } from './components'
import { EmptyState, ErrorState, LoadingState } from './states'
import { useRunData } from './useRunData'

function RunPicker({
  runId,
  onRunIdChange,
  onReload,
  canReload,
}: {
  runId: string
  onRunIdChange: (runId: string) => void
  onReload: () => void
  canReload: boolean
}) {
  const [draft, setDraft] = useState(runId)
  return (
    <div className="ws-toolbar">
      <input
        value={draft}
        placeholder="粘贴 Run ID（本项目没有“列出我的 Run”的端点，也没有跨用户队列）"
        onChange={(event) => setDraft(event.target.value)}
        aria-label="Run ID"
      />
      <button type="button" className="ws-button ws-button-primary" onClick={() => onRunIdChange(draft)}>
        加载
      </button>
      <button type="button" className="ws-button" onClick={onReload} disabled={!canReload}>
        重新读取
      </button>
    </div>
  )
}

function useScreenRun(token: string, runId: string) {
  const data = useRunData(runId, token)
  return {
    ...data,
    failureTitle: data.failure
      ? `${data.failure.message}（${data.failure.errorCode}${data.failure.status ? ` · HTTP ${data.failure.status}` : ''}）`
      : '',
  }
}

export function MissionCenter({
  token,
  runId,
  onRunIdChange,
}: {
  token: string
  runId: string
  onRunIdChange: (runId: string) => void
}) {
  const { run, events, failure, loading, reload, failureTitle } = useScreenRun(token, runId)

  return (
    <div className="ws-stack">
      <RunPicker runId={runId} onRunIdChange={onRunIdChange} onReload={reload} canReload={Boolean(runId.trim())} />

      {loading ? <LoadingState label="正在读取这个 Run…" /> : null}
      {failure ? <ErrorState title={failureTitle} hint="无权限与不存在在后端刻意不可区分。" /> : null}
      {!runId.trim() ? (
        <EmptyState
          title="先选定一个 Run"
          hint="客户在「发起售后」里发一句话后，Run ID 会带到「处理进度与结果」；运营视角需要你粘贴一个有权限读的 Run ID。"
        />
      ) : null}

      {run ? (
        <>
          <RunCard run={run} />

          <section className="ws-card">
            <header className="ws-card-head">
              <div className="ws-card-title">
                <span className="ws-card-kicker">SAFETY</span>
                <span>安全边界（六项检查）</span>
              </div>
              <span className="ws-badge ws-badge-muted">只显示响应能证明的事实</span>
            </header>
            <div className="ws-grid-2">
              {safetyFromRun(run).map((check) => (
                <SafetyEventCard key={check.title} {...check} />
              ))}
            </div>
          </section>

          <section className="ws-card">
            <header className="ws-card-head">
              <div className="ws-card-title">
                <span className="ws-card-kicker">TIMELINE</span>
                <span>执行路径</span>
              </div>
              <span className="ws-badge ws-badge-neutral">{events.length} 条记录</span>
            </header>
            <Timeline events={events} />
          </section>

          <EvidencePanel
            items={[
              { label: '订单事实', value: 'Java 本人订单/详情' },
              { label: '物流事实', value: '本次 Run 已收集的物流证据（T086 投影）' },
              { label: '资格事实', value: 'Java eligibility 规则码/原因码（T086 投影）' },
            ]}
          />

          <section className="ws-card">
            <header className="ws-card-head">
              <div className="ws-card-title">
                <span className="ws-card-kicker">METRICS</span>
                <span>运营指标</span>
              </div>
              <span className="ws-badge ws-badge-warn">无测量数据</span>
            </header>
            <div className="ws-grid-2">
              <MetricCard
                label="自动完成率"
                value={null}
                source="需要跨 Run 聚合；当前既无聚合端点，也无版本化报告（T071–T083 未实现）"
              />
              <MetricCard
                label="人工介入率"
                value={null}
                source="同上：分母天然跨用户，需先有授权设计（ui-productization.md §F）"
              />
            </div>
            <p className="ws-note">
              这里刻意不显示任何百分比：没有测量就不能有数字，更没有“零风险”“节省成本”这类结论。
            </p>
          </section>
        </>
      ) : null}
    </div>
  )
}

export function RunReplayScreen({
  token,
  runId,
  onRunIdChange,
}: {
  token: string
  runId: string
  onRunIdChange: (runId: string) => void
}) {
  const { run, events, failure, loading, reload, failureTitle } = useScreenRun(token, runId)

  return (
    <div className="ws-stack">
      <RunPicker runId={runId} onRunIdChange={onRunIdChange} onReload={reload} canReload={Boolean(runId.trim())} />

      {loading ? <LoadingState label="正在读取执行记录…" /> : null}
      {failure ? <ErrorState title={failureTitle} /> : null}
      {!runId.trim() ? (
        <EmptyState title="没有选定的 Run" hint="回放需要具体 Run ID；页面不会伪造一条路径。" />
      ) : null}

      {run ? (
        <>
          <section className="ws-card">
            <header className="ws-card-head">
              <div className="ws-card-title">
                <span className="ws-card-kicker">REPLAY</span>
                <span className="ws-mono">{run.runId}</span>
              </div>
              <span className="ws-badge ws-badge-info">回放 · 非实时</span>
            </header>
            <p className="ws-note">
              节点名取自真实图 `agent-service/app/agent/routing.py:65-81`；**没走过的节点保持灰色，不标完成**。
              记录只包含 `STATE_TRANSITION` 与 `TOOL_CALL` 两类事件（契约声明了 9 类，生产只产生 2 类，
              属 T092 的增量）。
            </p>
            <Timeline events={events} />
          </section>
        </>
      ) : null}
    </div>
  )
}

export function SafetyCenterScreen({
  token,
  runId,
  onRunIdChange,
}: {
  token: string
  runId: string
  onRunIdChange: (runId: string) => void
}) {
  const { run, failure, loading, reload, failureTitle } = useScreenRun(token, runId)

  return (
    <div className="ws-stack">
      <RunPicker runId={runId} onRunIdChange={onRunIdChange} onReload={reload} canReload={Boolean(runId.trim())} />

      <section className="ws-card">
        <header className="ws-card-head">
          <div className="ws-card-title">
            <span className="ws-card-kicker">SCOPE</span>
            <span>这里为什么没有“所有安全停止”的列表</span>
          </div>
          <span className="ws-badge ws-badge-warn">能力缺口</span>
        </header>
        <p className="ws-note">
          Agent 侧的唯一授权入口是 owner-scoped 的单条读取（`get_run_for_owner`），跨 owner 一律 403；
          `RunStore` 只有 `WHERE run_id = %s` 三条 SQL，**没有任何按状态列出、计数或聚合的方法**。
          因此「列出全部 SAFE_STOP / ESCALATED / FAILED」在当前模型下写不出来 —— 要做它，必须先有
          role / scope 设计（`ui-productization.md` §D、§F），而不是放宽 owner 谓词。
        </p>
        <div className="ws-grid-2">
          <MetricCard label="安全停止次数" value={null} source="需要跨 Run 聚合；无该端点" />
          <MetricCard label="转人工次数" value={null} source="同上；且分母跨用户" />
        </div>
      </section>

      {loading ? <LoadingState label="正在读取这个 Run…" /> : null}
      {failure ? <ErrorState title={failureTitle} /> : null}
      {!runId.trim() ? (
        <EmptyState title="选定一个 Run 查看它的边界检查" hint="单个 Run 的六项检查是今天能证明的部分。" />
      ) : null}

      {run ? (
        <section className="ws-card">
          <header className="ws-card-head">
            <div className="ws-card-title">
              <span className="ws-card-kicker">CHECKS</span>
              <span className="ws-mono">{run.runId}</span>
            </div>
          </header>
          <div className="ws-grid-2">
            {safetyFromRun(run).map((check) => (
              <SafetyEventCard key={check.title} {...check} />
            ))}
          </div>
        </section>
      ) : null}
    </div>
  )
}
