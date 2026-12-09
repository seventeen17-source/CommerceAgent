/**
 * 判断轨分组：把真实节点名映射到 `ui/pages.md` 定义的七个展示分组。
 *
 * 节点名来自 `agent-service/app/agent/routing.py:65-81`（14 个），这里不做任何猜测：
 * 未列出的节点名进 `other`，页面会把它单独显示出来，而不是塞进某个分组假装认识。
 *
 * 重要语义（pages.md:52）：七个分组是**展示分组**，不是 Agent 必须走的固定七步。
 * 本次没有经过的分组必须显示"未执行 / 不适用"，不得标完成，也不得推断。
 */

import type { RunEvent } from './types'

export type DisplayGroupId =
  | 'intent'
  | 'order'
  | 'evidence'
  | 'decision'
  | 'hitl'
  | 'tool'
  | 'verification'

export const DISPLAY_GROUPS: { id: DisplayGroupId; en: string; zh: string }[] = [
  { id: 'intent', en: 'Intent Understanding', zh: '请求理解' },
  { id: 'order', en: 'Order Resolution', zh: '订单定位' },
  { id: 'evidence', en: 'Evidence Collection', zh: '证据收集' },
  { id: 'decision', en: 'Decision Making', zh: '业务判断' },
  { id: 'hitl', en: 'Human-in-the-loop', zh: '风险边界' },
  { id: 'tool', en: 'Tool Execution', zh: '工具执行' },
  { id: 'verification', en: 'Verification', zh: '结果验证' },
]

/** routing.py 的真实节点 → 展示分组。 */
const NODE_TO_GROUP: Record<string, DisplayGroupId> = {
  understand: 'intent',
  resolve_order: 'order',
  decide_evidence: 'evidence',
  execute_evidence: 'evidence',
  check_eligibility: 'decision',
  request_approval: 'hitl',
  waiting_approval: 'hitl',
  refund_write: 'tool',
  return_write: 'tool',
  verify: 'verification',
}

/** 分支与终态节点：它们是"实际走到的岔路"，不套进七组模板（pages.md:52）。 */
export const BRANCH_NODES = ['waiting_user', 'safe_stop', 'escalate_or_safe_stop', 'finalize']

export const NODE_ZH: Record<string, string> = {
  understand: '理解请求',
  resolve_order: '定位订单',
  decide_evidence: '决定下一个证据',
  execute_evidence: '读取证据',
  check_eligibility: '资格判定',
  request_approval: '请求人工审批',
  waiting_approval: '等待人工审核',
  refund_write: '退款写入',
  return_write: '退货写入',
  verify: '回读权威核验',
  waiting_user: '等待你补充信息',
  safe_stop: '安全停止',
  escalate_or_safe_stop: '转人工或安全停止',
  finalize: '结束本次执行',
}

export type GroupedTrace = {
  groups: { id: DisplayGroupId; en: string; zh: string; events: RunEvent[] }[]
  branches: RunEvent[]
  /** 节点名为空或不在上表里的事件 —— 单独列出，避免"看起来都认识"。 */
  other: RunEvent[]
}

export function groupTrace(events: RunEvent[]): GroupedTrace {
  const buckets: Record<string, RunEvent[]> = {}
  const branches: RunEvent[] = []
  const other: RunEvent[] = []

  for (const event of events) {
    const node = event.node ?? null
    if (node && BRANCH_NODES.includes(node)) {
      branches.push(event)
      continue
    }
    const group = node ? NODE_TO_GROUP[node] : undefined
    if (group) {
      buckets[group] = [...(buckets[group] ?? []), event]
      continue
    }
    // 事件没有 node 时，toolName 仍然能定位到"工具执行"这一组；其余归 other。
    if (!node && event.toolName) {
      buckets.tool = [...(buckets.tool ?? []), event]
      continue
    }
    other.push(event)
  }

  return {
    groups: DISPLAY_GROUPS.map((group) => ({ ...group, events: buckets[group.id] ?? [] })),
    branches,
    other,
  }
}
