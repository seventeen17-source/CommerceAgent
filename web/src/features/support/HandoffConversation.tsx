/**
 * Support-only view of a run that was handed to a person: what the customer wrote and what the run
 * asked in between, read from the Agent by the run id on the ticket.
 *
 * Read-only on purpose. The page holds no ticket state and offers no action on the run: the ticket
 * lives in Java, and this is only the context for working it. The token stays in component memory.
 */
import { useState } from 'react'

import {
  conversationError,
  conversationLines,
  type RunConversation,
} from './conversation'

const panel: React.CSSProperties = {
  border: '1px solid #d8dee9',
  borderRadius: 10,
  padding: 18,
  background: '#ffffff',
}
const small: React.CSSProperties = { fontSize: 13, color: '#5b6472', overflowWrap: 'anywhere' }

const bubble = (fromCustomer: boolean): React.CSSProperties => ({
  maxWidth: '78%',
  alignSelf: fromCustomer ? 'flex-end' : 'flex-start',
  background: fromCustomer ? '#eef5f8' : '#f6f8fa',
  border: '1px solid #d8dee9',
  borderRadius: 10,
  padding: '8px 12px',
  overflowWrap: 'anywhere',
  whiteSpace: 'pre-wrap',
})

export function HandoffConversation() {
  const [token, setToken] = useState('')
  const [runId, setRunId] = useState('')
  const [conversation, setConversation] = useState<RunConversation | null>(null)
  const [loading, setLoading] = useState(false)
  const [message, setMessage] = useState('')
  const ready = Boolean(token.trim() && runId.trim())

  async function read() {
    if (!ready || loading) return
    setLoading(true)
    setMessage('')
    setConversation(null)
    try {
      // The Agent decides who may read this: SUPPORT only, and only a handed-off run.
      const response = await fetch(
        `/agent/operations/runs/${encodeURIComponent(runId.trim())}/conversation`,
        { headers: { Authorization: `Bearer ${token.trim()}` } },
      )
      if (!response.ok) {
        setMessage(conversationError(response.status))
        return
      }
      setConversation((await response.json()) as RunConversation)
    } catch {
      setMessage('网络请求未能完成，请检查 Agent 服务。')
    } finally {
      setLoading(false)
    }
  }

  const lines = conversation ? conversationLines(conversation) : []

  return (
    <main style={{ textAlign: 'left', padding: '24px 28px', width: '100%', boxSizing: 'border-box' }}>
      <h1 style={{ fontSize: 26, margin: '0 0 8px' }}>人工接手 · 对话记录</h1>
      <p style={{ ...small, marginBottom: 18 }}>
        仅供 SUPPORT（客服）使用。用工单上的 Run ID 读取顾客说过的话和系统的追问；只读，不能在这里操作 Run。
      </p>
      <section style={{ ...panel, display: 'grid', gap: 9, marginBottom: 20 }}>
        <label htmlFor="support-token" style={small}>客服 Token（仅在页面内存中使用）</label>
        <input
          id="support-token"
          type="password"
          value={token}
          onChange={(event) => {
            setToken(event.target.value)
            setConversation(null)
            setMessage('')
          }}
          placeholder="粘贴 SUPPORT 身份的 Bearer Token"
          autoComplete="off"
          style={{ padding: 10, width: '100%', boxSizing: 'border-box' }}
        />
        <label htmlFor="support-run-id" style={small}>Run ID（工单上的 runId）</label>
        <input
          id="support-run-id"
          value={runId}
          onChange={(event) => {
            // What is on screen belongs to the run that was read, not to the id now being typed.
            setRunId(event.target.value)
            setConversation(null)
            setMessage('')
          }}
          placeholder="例如 3f6c0c1e-…"
          autoComplete="off"
          style={{ padding: 10, width: '100%', boxSizing: 'border-box' }}
        />
        <div>
          <button onClick={() => void read()} disabled={!ready || loading}>
            {loading ? '读取中…' : '读取对话'}
          </button>
        </div>
      </section>
      {message ? <p role="status" style={{ ...small, marginBottom: 18 }}>{message}</p> : null}
      {conversation ? (
        <section style={panel} aria-label="对话记录">
          <dl style={{ display: 'grid', gridTemplateColumns: '90px minmax(0,1fr)', gap: '6px 12px', fontSize: 14, margin: '0 0 14px', overflowWrap: 'anywhere' }}>
            <dt>工单</dt><dd style={{ margin: 0 }}>{conversation.supportTicketId ?? '—'}</dd>
            <dt>Run</dt><dd style={{ margin: 0 }}>{conversation.runId}</dd>
            <dt>状态</dt><dd style={{ margin: 0 }}>{conversation.status}</dd>
          </dl>
          {conversation.checkpointCompactedAt ? (
            <p role="status" style={small}>
              对话内容已于 {new Date(conversation.checkpointCompactedAt).toLocaleString('zh-CN')} 按保留期清理，无法再读取。
            </p>
          ) : lines.length === 0 ? (
            <p style={small}>这个 Run 没有可显示的对话。</p>
          ) : (
            <ol style={{ listStyle: 'none', padding: 0, margin: 0, display: 'flex', flexDirection: 'column', gap: 10 }}>
              {lines.map((line) => (
                <li key={line.key} style={bubble(line.speaker === 'customer')}>
                  <div style={small}>{line.speaker === 'customer' ? '顾客' : '系统追问'}</div>
                  <div>{line.text}</div>
                  {line.speaker === 'agent' && line.candidateOrderIds.length > 0 ? (
                    <div style={small}>当时列出的订单：{line.candidateOrderIds.join('、')}</div>
                  ) : null}
                </li>
              ))}
            </ol>
          )}
        </section>
      ) : null}
    </main>
  )
}
