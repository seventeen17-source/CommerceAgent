import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'

import { IdentityProvider } from '../workspace/identity'
import { LoginPage } from './LoginPage'

function response(body: unknown, status = 200): Response {
  return { ok: status >= 200 && status < 300, status, json: async () => body } as Response
}

function renderLogin() {
  const fetchMock = vi.fn(async () => response({ errorCode: 'AUTH_REQUIRED', message: 'x' }, 401))
  vi.stubGlobal('fetch', fetchMock)
  const view = render(
    <IdentityProvider>
      <LoginPage />
    </IdentityProvider>,
  )
  return { fetchMock, ...view }
}

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
  localStorage.clear()
})

describe('LoginPage (T096)', () => {
  it('refuses an empty form without calling the backend', () => {
    const { fetchMock } = renderLogin()
    fireEvent.click(screen.getByRole('button', { name: '登录' }))

    expect(screen.getByText('请填写用户名和密码。')).toBeTruthy()
    expect(fetchMock).not.toHaveBeenCalled()
  })

  it('posts the credential to the anonymous login endpoint', async () => {
    const { fetchMock } = renderLogin()
    fireEvent.change(screen.getByLabelText('用户名'), { target: { value: 'customer-001' } })
    fireEvent.change(screen.getByLabelText('密码'), { target: { value: 'demo1234' } })
    fireEvent.click(screen.getByRole('button', { name: '登录' }))

    await screen.findByText('用户名或密码不正确。')
    expect(fetchMock).toHaveBeenCalledWith(
      '/commerce/auth/login',
      expect.objectContaining({
        method: 'POST',
        body: JSON.stringify({ username: 'customer-001', password: 'demo1234' }),
      }),
    )
    // No Authorization header: an empty bearer can be rejected by the token filter before the login
    // endpoint is reached, which would look like a wrong password.
    const [, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit]
    expect((init.headers as Record<string, string>).Authorization).toBeUndefined()
  })

  it('shows one message for a rejected credential and persists nothing', async () => {
    const { fetchMock } = renderLogin()
    fireEvent.change(screen.getByLabelText('用户名'), { target: { value: 'customer-001' } })
    fireEvent.change(screen.getByLabelText('密码'), { target: { value: 'wrong' } })
    fireEvent.click(screen.getByRole('button', { name: '登录' }))

    expect(await screen.findByText('用户名或密码不正确。')).toBeTruthy()
    expect(fetchMock).toHaveBeenCalledTimes(1)
    expect(localStorage.length).toBe(0)
  })

  it('toggles password visibility without changing the value', () => {
    renderLogin()
    const password = screen.getByLabelText('密码') as HTMLInputElement
    fireEvent.change(password, { target: { value: 'demo1234' } })

    fireEvent.click(screen.getByRole('button', { name: '显示' }))
    expect((screen.getByLabelText('密码') as HTMLInputElement).type).toBe('text')
    expect((screen.getByLabelText('密码') as HTMLInputElement).value).toBe('demo1234')

    fireEvent.click(screen.getByRole('button', { name: '隐藏' }))
    expect((screen.getByLabelText('密码') as HTMLInputElement).type).toBe('password')
  })
})
