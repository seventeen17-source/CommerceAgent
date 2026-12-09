import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react'

import { IdentityProvider } from './identity'
import { WorkspaceShell } from './WorkspaceShell'

function response(body: unknown, status = 200): Response {
  return { ok: status >= 200 && status < 300, status, json: async () => body } as Response
}

type Options = { orders?: unknown[]; role?: 'CUSTOMER' | 'APPROVER'; loginStatus?: number }

/**
 * One stubbed transport for both protocols the shell speaks: the anonymous login endpoint and the
 * authenticated reads. Keeping it in one place is what lets the tests assert *when* each is called —
 * "no request before login" only means something if the same mock would have caught one.
 */
function renderShell({ orders = [], role = 'CUSTOMER', loginStatus = 200 }: Options = {}) {
  const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
    const url = String(input)
    if (url.includes('/auth/login')) {
      return loginStatus === 200
        ? response({
            token: 'issued-token',
            userId: role === 'APPROVER' ? 'approver-001' : 'customer-001',
            role,
            expiresAt: '2026-12-31T00:00:00Z',
          })
        : response({ errorCode: 'AUTH_REQUIRED', message: 'Username or password is incorrect' }, loginStatus)
    }
    return response(orders)
  })
  vi.stubGlobal('fetch', fetchMock)
  return {
    fetchMock,
    ...render(
      <IdentityProvider>
        <WorkspaceShell />
      </IdentityProvider>,
    ),
  }
}

/**
 * Queries go through roles, not text: several labels intentionally appear both as a sidebar entry and
 * as the screen heading, and an ambiguous query would be testing the test.
 */
const nav = (name: string) => screen.getByRole('button', { name })
const navQuery = (name: string) => screen.queryByRole('button', { name })

function signIn(username = 'customer-001', password = 'demo1234') {
  fireEvent.change(screen.getByLabelText('用户名'), { target: { value: username } })
  fireEvent.change(screen.getByLabelText('密码'), { target: { value: password } })
  fireEvent.click(screen.getByRole('button', { name: '登录' }))
}

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
  localStorage.clear()
})

describe('WorkspaceShell (T087 + T096 login)', () => {
  it('shows the login page first and calls no API before submit', () => {
    const { fetchMock } = renderShell()

    expect(screen.getByRole('heading', { name: '登录' })).toBeTruthy()
    expect(navQuery('我的订单')).toBeNull()
    expect(fetchMock).not.toHaveBeenCalled()
  })

  it('signing in opens the customer workspace and keeps the Flow Playground reachable', async () => {
    renderShell()
    signIn()

    expect(await screen.findByText('说说你遇到的问题')).toBeTruthy()
    expect(screen.queryByText('CommerceAgent Flow Playground')).toBeNull()

    fireEvent.click(nav('内部调试 · Flow Playground'))
    expect(screen.getByText('CommerceAgent Flow Playground')).toBeTruthy()
    // The Playground's own case card is the pre-existing verification entry point; if the migration
    // had replaced the host instead of re-hosting it, this would be missing.
    expect(screen.getByText(/耳机物流好久没动/)).toBeTruthy()
  })

  it('reads the authoritative order list only after login', async () => {
    const { fetchMock } = renderShell({
      orders: [
        {
          orderId: 'order-001',
          productSummary: '无线耳机',
          status: 'SHIPPED',
          createdAt: '2026-09-12T00:00:00Z',
        },
      ],
    })
    expect(fetchMock).not.toHaveBeenCalled()

    signIn()
    await screen.findByText('说说你遇到的问题')
    fireEvent.click(nav('我的订单'))

    expect(await screen.findByText('订单号')).toBeTruthy()
    expect(screen.getByText('无线耳机')).toBeTruthy()
  })

  it('does not offer operator entries to a customer identity', async () => {
    renderShell()
    signIn()

    await screen.findByText('说说你遇到的问题')
    expect(screen.getByTestId('identity-chip').textContent).toContain('客户')
    expect(screen.getByTestId('identity-chip').textContent).toContain('customer-001')
    expect(navQuery('Mission Center')).toBeNull()
    expect(navQuery('人工协作')).toBeNull()
  })

  it('gives an approver the operator navigation and states its gaps instead of inventing numbers', async () => {
    renderShell({ role: 'APPROVER' })
    signIn('approver-001')

    expect(await screen.findByRole('heading', { name: 'Agent Mission Center' })).toBeTruthy()
    expect(nav('人工协作')).toBeTruthy()

    fireEvent.click(nav('Safety Center'))
    expect(screen.getByText(/为什么没有/)).toBeTruthy()
    expect(screen.getAllByText('无测量数据').length).toBeGreaterThanOrEqual(2)
  })

  it('keeps the issued credential out of storage and out of the markup', async () => {
    renderShell()
    signIn()

    await screen.findByText('说说你遇到的问题')
    expect(localStorage.length).toBe(0)
    expect(document.body.innerHTML).not.toContain('issued-token')
  })

  it('stays on the login page when the credential is rejected', async () => {
    renderShell({ loginStatus: 401 })
    signIn('customer-001', 'wrong-password')

    expect(await screen.findByText('用户名或密码不正确。')).toBeTruthy()
    expect(navQuery('我的订单')).toBeNull()
    expect(localStorage.length).toBe(0)
  })

  it('logging out returns to the login page and clears the conversation', async () => {
    renderShell()
    signIn()
    await screen.findByText('说说你遇到的问题')

    const composer = screen.getByPlaceholderText('说说你的问题…') as HTMLInputElement
    fireEvent.change(composer, { target: { value: '我要退款' } })
    expect(composer.value).toBe('我要退款')

    fireEvent.click(
      within(screen.getByRole('navigation', { name: '工作台导航' })).getByRole('button', {
        name: '当前会话',
      }),
    )
    fireEvent.click(screen.getByRole('button', { name: '退出登录' }))

    expect(screen.getByRole('heading', { name: '登录' })).toBeTruthy()
    signIn()
    await screen.findByRole('heading', { name: '当前会话' })
    fireEvent.click(nav('发起售后'))
    expect(await screen.findByPlaceholderText('说说你的问题…')).toBeTruthy()
    expect((screen.getByPlaceholderText('说说你的问题…') as HTMLInputElement).value).toBe('')
  })
})
