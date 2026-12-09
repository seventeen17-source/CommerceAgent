import { cleanup, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { getLogistics, getOrder, getRun, getRunTrace } from '../api'
import type { RunView } from '../types'
import { RunReplay } from './RunReplay'

vi.mock('../api', () => ({
  getRun: vi.fn(),
  getRunTrace: vi.fn(),
  getOrder: vi.fn(),
  getLogistics: vi.fn(),
}))

const mockedGetRun = vi.mocked(getRun)
const mockedGetRunTrace = vi.mocked(getRunTrace)
const mockedGetOrder = vi.mocked(getOrder)
const mockedGetLogistics = vi.mocked(getLogistics)

function success<T>(data: T) {
  return Promise.resolve({ ok: true as const, data })
}

function renderScenario(run: RunView, amount: number) {
  mockedGetRun.mockReturnValue(success(run))
  mockedGetRunTrace.mockReturnValue(
    success([
      {
        eventType: 'STATE_TRANSITION',
        node: 'understand',
        status: 'COMPLETED',
        timestamp: '2026-10-15T01:00:00Z',
      },
      {
        eventType: 'STATE_TRANSITION',
        node: run.status === 'WAITING_APPROVAL' ? 'waiting_approval' : 'verify',
        status: run.status,
        timestamp: '2026-10-15T01:00:01Z',
      },
    ]),
  )
  mockedGetOrder.mockReturnValue(
    success({
      orderId: run.resolvedOrderId ?? 'order-001',
      status: 'SHIPPED',
      totalAmount: amount,
      currency: 'CNY',
      afterSalesStatus: null,
      items: [{ productName: '无线耳机', productCategory: 'ELECTRONICS' }],
    }),
  )
  mockedGetLogistics.mockReturnValue(
    success({
      status: 'IN_TRANSIT',
      signed: false,
      lastMeaningfulEventAt: '2026-10-12T01:00:00Z',
      stalledHours: 72,
    }),
  )

  return render(<RunReplay runId={run.runId} token="test-token" />)
}

beforeEach(() => {
  vi.clearAllMocks()
})

afterEach(() => {
  cleanup()
})

describe('RunReplay (T106)', () => {
  it('renders the V02 verified path without inventing an approval threshold', async () => {
    renderScenario(
      {
        runId: 'run-v02',
        status: 'COMPLETED',
        intent: 'LOGISTICS_REFUND',
        resolvedOrderId: 'order-001',
        currentNode: 'finalize',
        stepCount: 7,
        verificationStatus: 'VERIFIED_SUCCESS',
        verifiedRefundRequestId: 'refund-001',
      },
      199,
    )

    expect(await screen.findAllByText('未进入人工审批 · 已执行并核验成功')).toHaveLength(2)
    expect(screen.getAllByText('CNY 199')).toHaveLength(2)
    expect(screen.getByText(/approval_threshold 随契约同批发布/)).toBeTruthy()
    expect(screen.getAllByText(/VERIFIED_SUCCESS/)).toHaveLength(2)
  })

  it('renders the V05 approval boundary and never marks the write as verified', async () => {
    renderScenario(
      {
        runId: 'run-v05',
        status: 'WAITING_APPROVAL',
        intent: 'LOGISTICS_REFUND',
        resolvedOrderId: 'order-004',
        currentNode: 'waiting_approval',
        stepCount: 5,
        approvalRequestId: 'approval-004',
        verificationStatus: 'NOT_RUN',
      },
      399,
    )

    expect(await screen.findAllByText('已暂停 · 等待人工审批')).toHaveLength(2)
    expect(screen.getAllByText('CNY 399')).toHaveLength(2)
    expect(screen.getByText(/阈值与规则码尚未投影/)).toBeTruthy()
    expect(screen.queryByText('权威回读确认成功')).toBeNull()
  })

  it('keeps UNKNOWN visually and semantically distinct from failure and success', async () => {
    renderScenario(
      {
        runId: 'run-unknown',
        status: 'COMPLETED',
        resolvedOrderId: 'order-001',
        currentNode: 'verify',
        stepCount: 7,
        verificationStatus: 'UNKNOWN',
      },
      199,
    )

    expect(await screen.findByText(/UNKNOWN · 结果未知，尚不能确认/)).toBeTruthy()
    expect(screen.queryByText('权威回读确认成功')).toBeNull()
    expect(screen.queryByText('执行失败')).toBeNull()
  })
})
