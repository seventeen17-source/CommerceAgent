import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'

import { HandoffConversation } from './HandoffConversation'
import { conversationError, conversationLines, type RunConversation } from './conversation'

const handedOff: RunConversation = {
  runId: 'run-001',
  status: 'ESCALATED',
  supportTicketId: 'ticket-001',
  turns: [
    { index: 0, role: 'USER', text: '帮我退了' },
    { index: 1, role: 'USER', text: '就那个啊' },
    { index: 2, role: 'USER', text: '别问了，转人工' },
  ],
  questions: [
    { afterTurn: 0, kind: 'ORDER_AMBIGUOUS', candidateOrderIds: ['order-101', 'order-102'] },
    { afterTurn: 1, kind: 'ORDER_AMBIGUOUS', candidateOrderIds: ['order-101', 'order-102'] },
  ],
  checkpointCompactedAt: null,
}

function response(body: unknown, status = 200): Response {
  return { ok: status >= 200 && status < 300, status, json: async () => body } as Response
}

function fill(runId = 'run-001') {
  fireEvent.change(screen.getByLabelText(/客服 Token/), { target: { value: 'secret' } })
  fireEvent.change(screen.getByLabelText(/Run ID/), { target: { value: runId } })
  fireEvent.click(screen.getByText('读取对话'))
}

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

describe('conversationLines', () => {
  it('puts each question right after the turn it followed', () => {
    const lines = conversationLines(handedOff)

    expect(lines.map((line) => line.speaker)).toEqual([
      'customer',
      'agent',
      'customer',
      'agent',
      'customer',
    ])
    expect(lines[1].text).toContain('哪一笔')
  })

  it('orders turns by index even if the list arrives shuffled', () => {
    const shuffled = { ...handedOff, turns: [...handedOff.turns].reverse(), questions: [] }

    expect(conversationLines(shuffled).map((line) => line.text)).toEqual([
      '帮我退了',
      '就那个啊',
      '别问了，转人工',
    ])
  })
})

describe('HandoffConversation', () => {
  it('reads the conversation with the support token and shows both sides in order', async () => {
    const fetch = vi.fn(async () => response(handedOff))
    vi.stubGlobal('fetch', fetch)
    render(<HandoffConversation />)
    fill()

    expect(await screen.findByText('别问了，转人工')).toBeTruthy()
    expect(screen.getByText('ticket-001')).toBeTruthy()
    expect(screen.getAllByText('系统追问')).toHaveLength(2)
    expect(screen.getAllByText(/order-101、order-102/)).toHaveLength(2)
    expect(fetch).toHaveBeenCalledWith(
      '/agent/operations/runs/run-001/conversation',
      expect.objectContaining({ headers: { Authorization: 'Bearer secret' } }),
    )
  })

  it('says the text is gone when retention reclaimed it, instead of showing an empty chat', async () => {
    const reclaimed = {
      ...handedOff,
      turns: [],
      questions: [],
      checkpointCompactedAt: '2026-12-31T00:00:00Z',
    }
    vi.stubGlobal('fetch', vi.fn(async () => response(reclaimed)))
    render(<HandoffConversation />)
    fill()

    expect(await screen.findByText(/按保留期清理/)).toBeTruthy()
  })

  it('shows nothing from a refused read', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => response({ detail: 'ACCESS_DENIED' }, 403)))
    render(<HandoffConversation />)
    fill()

    expect(await screen.findByText(/SUPPORT（客服）身份/)).toBeTruthy()
    expect(screen.queryByLabelText('对话记录')).toBeNull()
  })

  it('clears what was read as soon as the run id is edited', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => response(handedOff)))
    render(<HandoffConversation />)
    fill()
    expect(await screen.findByLabelText('对话记录')).toBeTruthy()

    fireEvent.change(screen.getByLabelText(/Run ID/), { target: { value: 'run-002' } })

    expect(screen.queryByLabelText('对话记录')).toBeNull()
    expect(screen.queryByText('帮我退了')).toBeNull()
  })

  it('maps each refusal to its own sentence', () => {
    expect(conversationError(401)).toContain('过期')
    expect(conversationError(404)).toContain('Run ID')
    expect(conversationError(409)).toContain('没有转人工')
  })
})
