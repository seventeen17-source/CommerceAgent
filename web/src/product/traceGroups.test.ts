import { describe, expect, it } from 'vitest'

import { groupTrace } from './traceGroups'

describe('groupTrace (T106)', () => {
  it('keeps all seven display groups and isolates branches and unknown nodes', () => {
    const grouped = groupTrace([
      { eventType: 'STATE_TRANSITION', node: 'understand', timestamp: '2026-10-15T01:00:00Z' },
      { eventType: 'CLARIFICATION', node: 'waiting_user', timestamp: '2026-10-15T01:00:01Z' },
      { eventType: 'STATE_TRANSITION', node: 'future_node', timestamp: '2026-10-15T01:00:02Z' },
    ])

    expect(grouped.groups).toHaveLength(7)
    expect(grouped.groups.find((group) => group.id === 'intent')?.events).toHaveLength(1)
    expect(grouped.groups.find((group) => group.id === 'hitl')?.events).toHaveLength(0)
    expect(grouped.branches[0]?.node).toBe('waiting_user')
    expect(grouped.other[0]?.node).toBe('future_node')
  })
})
