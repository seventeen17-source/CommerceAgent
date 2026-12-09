/**
 * The one unauthenticated call in the product surface.
 *
 * It lives in its own module rather than in `workspace/api.ts` because that client always attaches the
 * caller's credential, and this request is the one that has none yet. Sending
 * `Authorization: Bearer ` (empty) to a resource server is not the same as sending nothing: it can be
 * rejected by the token filter before the login endpoint is ever reached, which would look like "wrong
 * password" to a user who typed the right one.
 */

import type { ApiResult } from '../workspace/api'

export type LoginResult = {
  token: string
  userId: string
  role: string
  expiresAt: string
}

export async function login(username: string, password: string): Promise<ApiResult<LoginResult>> {
  try {
    const response = await fetch('/commerce/auth/login', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ username, password }),
    })

    if (!response.ok) {
      let message: string | undefined
      let errorCode: string | undefined
      try {
        const body = (await response.json()) as { message?: string; errorCode?: string }
        message = body.message
        errorCode = body.errorCode
      } catch {
        // A body that is not the error envelope proves nothing; the status stands on its own.
      }
      return {
        ok: false,
        status: response.status,
        errorCode: errorCode ?? 'UNKNOWN',
        // The backend deliberately returns one message for every credential failure. Translating 401
        // into something more specific here would rebuild the username oracle in the browser.
        message:
          response.status === 401
            ? '用户名或密码不正确。'
            : response.status === 400
              ? '请填写用户名和密码。'
              : (message ?? '登录请求没有成功。'),
        retryable: response.status >= 500,
      }
    }

    return { ok: true, data: (await response.json()) as LoginResult }
  } catch {
    return {
      ok: false,
      status: 0,
      errorCode: 'NETWORK',
      message: '无法连接后端服务（Java :8080），请确认它正在运行。',
      retryable: true,
    }
  }
}
