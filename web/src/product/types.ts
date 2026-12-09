/**
 * Console 的前端类型：只镜像已发布契约（`contracts/agent-api.openapi.yaml`）。
 * 契约里没有的字段一律不加 —— 页面显示"未接入"，而不是先编一个。
 */

export type RunView = {
  runId: string
  status: string
  intent?: string | null
  resolvedOrderId?: string | null
  currentNode?: string | null
  nextAction?: string | null
  stepCount?: number
  finalAction?: string | null
  finalMessage?: string | null
  approvalRequestId?: string | null
  verificationStatus?: string | null
  verifiedRefundRequestId?: string | null
  errorCode?: string | null
  version?: number
  checkpointCompactedAt?: string | null
  clarification?: { kind: string; candidateOrderIds?: string[] } | null
}

export type RunEvent = {
  eventType: string
  node?: string | null
  toolName?: string | null
  status?: string | null
  errorCode?: string | null
  latencyMs?: number | null
  summary?: string | null
  timestamp: string
}
