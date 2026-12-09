/**
 * Thin typed access to the two authoritative services, through the dev proxy:
 *   /agent/...    -> Agent API  (/api/v1/agent/...)
 *   /commerce/... -> Java API   (/api/v1/...)
 *
 * Two rules this file exists to enforce:
 * 1. A non-2xx answer is never turned into empty data. Java's error envelope (`errorCode`,
 *    `message`, `retryable`, `traceId`) is surfaced as-is, so the page can say what actually
 *    happened instead of "暂无数据".
 * 2. Nothing here invents a field. Every type below mirrors a published contract; where the
 *    contract has no field yet (stopReason, safetyChecks, evidenceSummary, result) the UI must show
 *    "未接入" rather than a placeholder -- see `ui-productization.md` sections A/E.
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

export type OrderSummary = {
  orderId: string
  productSummary: string
  status: string
  createdAt: string
}

export type OrderItem = {
  productName: string
  productCategory: string
}

export type OrderDetail = {
  orderId: string
  status: string
  totalAmount: number
  currency: string
  afterSalesStatus?: string | null
  items?: OrderItem[]
}

export type LogisticsSnapshot = {
  status: string
  signed: boolean
  signedAt?: string | null
  lastMeaningfulEventAt?: string | null
  stalledHours?: number | null
}

export type ApiFailure = {
  ok: false
  status: number
  errorCode: string
  message: string
  retryable: boolean
}

export type ApiResult<T> = { ok: true; data: T } | ApiFailure

function describe(status: number, errorCode: string | undefined, fallback: string): ApiFailure {
  const known: Record<number, string> = {
    401: '凭证无效或已过期，请重新获取。',
    403: '当前身份没有这个权限（后端拒绝）。',
    404: '资源不存在，或者不属于当前身份 —— 两者后端刻意不可区分。',
    409: '请求与当前状态冲突，请先刷新。',
    503: '依赖服务暂时不可用。',
  }
  return {
    ok: false,
    status,
    errorCode: errorCode ?? 'UNKNOWN',
    message: known[status] ?? fallback,
    retryable: status >= 500,
  }
}

async function request<T>(path: string, token: string, init?: RequestInit): Promise<ApiResult<T>> {
  try {
    const response = await fetch(path, {
      ...init,
      headers: {
        ...(init?.body ? { 'Content-Type': 'application/json' } : {}),
        Authorization: `Bearer ${token.trim()}`,
        ...init?.headers,
      },
    })
    if (!response.ok) {
      let errorCode: string | undefined
      let message: string | undefined
      try {
        const body = (await response.json()) as { errorCode?: string; message?: string }
        errorCode = body.errorCode
        message = body.message
      } catch {
        // A body that is not the error envelope proves nothing about the outcome; the status stands.
      }
      return describe(response.status, errorCode, message ?? '请求没有成功。')
    }
    return { ok: true, data: (await response.json()) as T }
  } catch {
    return {
      ok: false,
      status: 0,
      errorCode: 'NETWORK',
      message: '网络请求未能确认结果，请检查服务是否在运行。',
      retryable: true,
    }
  }
}

export function getRun(runId: string, token: string) {
  return request<RunView>(`/agent/runs/${encodeURIComponent(runId.trim())}`, token)
}

export function getRunTrace(runId: string, token: string) {
  return request<RunEvent[]>(`/agent/runs/${encodeURIComponent(runId.trim())}/trace`, token)
}

export function createRun(message: string, token: string) {
  return request<RunView>('/agent/runs', token, { method: 'POST', body: JSON.stringify({ message }) })
}

export function listOrders(token: string) {
  return request<OrderSummary[]>('/commerce/orders', token)
}

export function getOrder(orderId: string, token: string) {
  return request<OrderDetail>(`/commerce/orders/${encodeURIComponent(orderId)}`, token)
}

export function getLogistics(orderId: string, token: string) {
  return request<LogisticsSnapshot>(
    `/commerce/orders/${encodeURIComponent(orderId)}/logistics`,
    token,
  )
}
