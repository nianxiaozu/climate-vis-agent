import { createContext, useContext, useEffect, useRef, useState, type ReactNode } from 'react'

import { ApiError, sendAgentMessage } from '../../api/client'
import type { AgentChatRequest, AgentChatResponse } from '../../api/types'

type TurnOutcome =
  | { status: 'pending' }
  | { status: 'answered'; response: AgentChatResponse }
  | { status: 'failed'; message: string; code?: string }

export interface ChatTurn {
  id: number
  request: AgentChatRequest
  filename: string | null
  outcome: TurnOutcome
}

interface ChatSessionValue {
  turns: ChatTurn[]
  draft: string
  setDraft: (draft: string) => void
  pending: boolean
  send: (context: AgentChatRequest['context'], filename: string | null) => void
  reset: () => void
}

const ChatSessionContext = createContext<ChatSessionValue | null>(null)

export const MAX_MESSAGE_LENGTH = 4000

export function ChatSessionProvider({ children }: { children: ReactNode }) {
  const [turns, setTurns] = useState<ChatTurn[]>([])
  const [draft, setDraft] = useState('')
  const nextId = useRef(0)
  const active = useRef<AbortController | null>(null)
  useEffect(() => () => active.current?.abort(), [])

  function send(context: AgentChatRequest['context'], filename: string | null) {
    const message = draft.trim()
    if (!message || message.length > MAX_MESSAGE_LENGTH || active.current) return

    const controller = new AbortController()
    active.current = controller
    const id = ++nextId.current
    const request = { message, context }
    setDraft('')
    setTurns((previous) => [...previous, { id, request, filename, outcome: { status: 'pending' } }])

    function finish(outcome: TurnOutcome) {
      if (controller.signal.aborted) return
      active.current = null
      setTurns((previous) => previous.map((turn) => turn.id === id ? { ...turn, outcome } : turn))
    }

    void sendAgentMessage(request, controller.signal).then(
      (response) => finish({ status: 'answered', response }),
      (error: unknown) => finish(error instanceof ApiError
        ? { status: 'failed', message: error.message, code: error.code }
        : { status: 'failed', message: '消息发送失败，请稍后重试。' }),
    )
  }

  function reset() {
    active.current?.abort()
    active.current = null
    setDraft('')
    setTurns([])
  }

  return (
    <ChatSessionContext.Provider value={{
      turns, draft, setDraft, pending: turns.at(-1)?.outcome.status === 'pending', send, reset,
    }}>
      {children}
    </ChatSessionContext.Provider>
  )
}

export function useChatSession() {
  const session = useContext(ChatSessionContext)
  if (!session) throw new Error('useChatSession must be used within ChatSessionProvider.')
  return session
}
