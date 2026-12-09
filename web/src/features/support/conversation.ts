/**
 * The handed-off conversation as a support agent reads it: one list, in the order it happened.
 *
 * The API returns the customer's turns and the run's questions as two lists, because that is how
 * they are stored. Interleaving them is a pure function kept out of the component so the ordering
 * rule -- a question sits right after the turn it followed -- is tested without a browser.
 */
import { clarificationTextFor, type ClarificationKind } from '../chat/clarification'

export type ConversationTurn = { index: number; role: string; text: string }
export type ConversationQuestion = {
  afterTurn: number
  kind: ClarificationKind
  candidateOrderIds: string[]
}
export type RunConversation = {
  runId: string
  status: string
  supportTicketId: string | null
  turns: ConversationTurn[]
  questions: ConversationQuestion[]
  checkpointCompactedAt: string | null
}

export type ConversationLine =
  | { speaker: 'customer'; key: string; text: string }
  | { speaker: 'agent'; key: string; text: string; candidateOrderIds: string[] }

/**
 * The question is worded with the same mapping the customer console uses, so support reads the
 * sentence the customer was shown rather than an enum. The run itself never stored a sentence.
 */
export function conversationLines(conversation: RunConversation): ConversationLine[] {
  const lines: ConversationLine[] = []
  const turns = [...conversation.turns].sort((a, b) => a.index - b.index)
  for (const turn of turns) {
    lines.push({ speaker: 'customer', key: `turn-${turn.index}`, text: turn.text })
    for (const question of conversation.questions) {
      if (question.afterTurn !== turn.index) continue
      lines.push({
        speaker: 'agent',
        key: `question-${turn.index}`,
        text: clarificationTextFor(question.kind),
        candidateOrderIds: question.candidateOrderIds,
      })
    }
  }
  return lines
}

export function conversationError(status: number): string {
  if (status === 401) return '凭证无效或已过期，请重新生成 SUPPORT Token。'
  if (status === 403) return '当前身份不能读取对话，请使用 SUPPORT（客服）身份。'
  if (status === 404) return '没有这个 Run，请核对工单上的 Run ID。'
  if (status === 409) return '这个 Run 没有转人工，不提供对话记录。'
  if (status >= 500) return 'Agent 服务暂时不可用，请稍后重试。'
  return '请求未成功，请核对凭证与 Run ID。'
}
