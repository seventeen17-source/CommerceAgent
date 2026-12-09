/**
 * Console 的数据访问层：只走两个权威服务，经 Vite dev proxy（`vite.config.ts`）。
 *   /agent/...    -> Agent API  (/api/v1/agent/...)
 *   /commerce/... -> Java API   (/api/v1/...)
 *
 * 三条规则，逐条对应 `ui/data-contract.md`：
 * 1. 非 2xx 绝不折算成"空数据"：后端 error envelope 原样上报，页面才能说清发生了什么。
 * 2. 不发明字段：类型只镜像已发布契约。契约没有的字段（stopReason / approvalRequired /
 *    approval_threshold / write.status / evidence 摘要 …）页面必须显示"未接入"，等 T085/T086。
 * 3. 凭据只存在于调用参数里，本模块不写入 localStorage / sessionStorage。
 */

import type { RunEvent, RunView } from './types'

export type { RunEvent, RunView }

export type OrderDetail = {
  orderId: string
  status: string
  totalAmount: number
  currency: string
  afterSalesStatus?: string | null
  items?: { productName: string; productCategory: string }[]
}

export type LogisticsSnapshot = {
  status: string
  signed: boolean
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
    401: '凭证无效或已过期，请重新获取 token。',
    403: '当前身份没有这个权限（后端拒绝）。',
    404: '资源不存在，或者不属于当前身份 —— 后端刻意不区分这两种情况。',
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
        // 非 envelope 的响应体证明不了任何结论，状态码本身仍然成立。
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

/** GET /api/v1/agent/runs/{runId} —— owner-scoped；APPROVER 不自动可读客户 Run。 */
export function getRun(runId: string, token: string) {
  return request<RunView>(`/agent/runs/${encodeURIComponent(runId.trim())}`, token)
}

/** GET /api/v1/agent/runs/{runId}/trace —— 已持久化事件，不是实时订阅。 */
export function getRunTrace(runId: string, token: string) {
  return request<RunEvent[]>(`/agent/runs/${encodeURIComponent(runId.trim())}/trace`, token)
}

/** POST /api/v1/agent/runs —— body 只有 message；创建即驱动，一次响应给出终态或澄清。 */
export function createRun(message: string, token: string) {
  return request<RunView>('/agent/runs', token, {
    method: 'POST',
    body: JSON.stringify({ message }),
  })
}

/** GET /api/v1/orders —— 本人订单列表（Java 权威读模型）。 */
export function listOrders(token: string) {
  return request<{ orderId: string; productSummary: string; status: string; createdAt: string }[]>(
    '/commerce/orders',
    token,
  )
}

/** GET /api/v1/orders/{orderId} —— 详情才给金额与类别。 */
export function getOrder(orderId: string, token: string) {
  return request<OrderDetail>(`/commerce/orders/${encodeURIComponent(orderId)}`, token)
}

/** GET /api/v1/orders/{orderId}/logistics —— 停滞时长由 Java 权威计算，前端不自己算。 */
export function getLogistics(orderId: string, token: string) {
  return request<LogisticsSnapshot>(
    `/commerce/orders/${encodeURIComponent(orderId)}/logistics`,
    token,
  )
}
