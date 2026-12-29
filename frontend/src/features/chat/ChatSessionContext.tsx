import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from 'react'
import { useLocation } from 'react-router-dom'

import {
  ApiError, createAgentConversation, getAgentConversationHistory, getAgentConversations, sendAgentMessage,
} from '../../api/client'
import type { AgentChatRequest, AgentChatResponse, AgentConversation, AgentConversationHistory } from '../../api/types'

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
  conversations: AgentConversation[]
  conversationId: string | null
  listing: boolean
  creating: boolean
  listError: string | null
  refreshConversations: () => void
  newConversation: () => void
  selectConversation: (id: string) => void
  turns: ChatTurn[]
  historyLoading: 'latest' | 'older' | null
  historyError: string | null
  hasOlder: boolean
  loadOlder: () => void
  retryHistory: () => void
  draft: string
  setDraft: (draft: string) => void
  pending: boolean
  send: (context: AgentChatRequest['context'], filename: string | null) => void
}

const ChatSessionContext = createContext<ChatSessionValue | null>(null)
const SELECTION_KEY = 'agent-active-conversation'
export const MAX_MESSAGE_LENGTH = 4000

function toChatTurn(turn: AgentConversationHistory['turns'][number]): ChatTurn {
  return {
    id: turn.id,
    request: { message: turn.message, context: turn.context },
    filename: turn.filename,
    outcome: turn.response
      ? { status: 'answered', response: turn.response }
      : { status: 'failed', message: turn.error?.message ?? '此轮对话失败。', code: turn.error?.code },
  }
}

function errorMessage(error: unknown, fallback: string) {
  return error instanceof ApiError ? error.message : fallback
}

export function ChatSessionProvider({ children }: { children: ReactNode }) {
  const { pathname } = useLocation()
  const [conversations, setConversations] = useState<AgentConversation[]>([])
  const [conversationId, setConversationId] = useState<string | null>(null)
  const [listing, setListing] = useState(false)
  const [creating, setCreating] = useState(false)
  const [listError, setListError] = useState<string | null>(null)
  const [turns, setTurns] = useState<ChatTurn[]>([])
  const [draft, setDraft] = useState('')
  const [pending, setPending] = useState(false)
  const [historyLoading, setHistoryLoading] = useState<'latest' | 'older' | null>(null)
  const [historyError, setHistoryError] = useState<string | null>(null)
  const [nextBefore, setNextBefore] = useState<number | null>(null)

  const initialListLoaded = useRef(false)
  const currentId = useRef<string | null>(null)
  const viewVersion = useRef(0)
  const nextOptimisticId = useRef(0)
  const listRequest = useRef<AbortController | null>(null)
  const historyRequest = useRef<AbortController | null>(null)
  const createRequest = useRef<AbortController | null>(null)
  const sendRequest = useRef<AbortController | null>(null)

  useEffect(() => () => {
    listRequest.current?.abort()
    historyRequest.current?.abort()
    createRequest.current?.abort()
    sendRequest.current?.abort()
  }, [])

  const loadHistory = useCallback(async (id: string, before?: number) => {
    historyRequest.current?.abort()
    const controller = new AbortController()
    historyRequest.current = controller
    setHistoryLoading(before === undefined ? 'latest' : 'older')
    setHistoryError(null)
    try {
      const result = await getAgentConversationHistory(id, before, controller.signal)
      if (controller.signal.aborted) return
      const loaded = result.turns.map(toChatTurn)
      setTurns((previous) => before === undefined ? loaded : [...loaded, ...previous])
      setNextBefore(result.next_before)
    } catch (error) {
      if (!controller.signal.aborted) setHistoryError(errorMessage(error, '读取会话历史失败。'))
    } finally {
      if (!controller.signal.aborted) {
        historyRequest.current = null
        setHistoryLoading(null)
      }
    }
  }, [])

  const openConversation = useCallback((id: string, options?: { isNew?: boolean; keepDraft?: boolean }) => {
    historyRequest.current?.abort()
    currentId.current = id
    viewVersion.current++
    setConversationId(id)
    setTurns([])
    setNextBefore(null)
    if (!options?.keepDraft) setDraft('')
    setHistoryError(null)
    setHistoryLoading(null)
    sessionStorage.setItem(SELECTION_KEY, id)
    if (!options?.isNew) void loadHistory(id)
  }, [loadHistory])

  const refreshConversations = useCallback(async () => {
    listRequest.current?.abort()
    const controller = new AbortController()
    listRequest.current = controller
    setListing(true)
    setListError(null)
    try {
      const items = await getAgentConversations(controller.signal)
      if (controller.signal.aborted) return
      setConversations(items)
      if (!initialListLoaded.current && !currentId.current && items.length) {
        const saved = sessionStorage.getItem(SELECTION_KEY)
        openConversation(items.find((item) => item.id === saved)?.id ?? items[0].id, { keepDraft: true })
      }
      initialListLoaded.current = true
    } catch (error) {
      if (!controller.signal.aborted) setListError(errorMessage(error, '读取会话列表失败。'))
    } finally {
      if (!controller.signal.aborted) setListing(false)
    }
  }, [openConversation])

  useEffect(() => {
    if (pathname === '/chat' && !initialListLoaded.current) void refreshConversations()
  }, [pathname, refreshConversations])

  async function startConversation(): Promise<string | null> {
    if (createRequest.current) return null
    const controller = new AbortController()
    createRequest.current = controller
    setCreating(true)
    setListError(null)
    try {
      const created = await createAgentConversation(controller.signal)
      if (controller.signal.aborted) return null
      setConversations((previous) => [created, ...previous.filter((item) => item.id !== created.id)])
      openConversation(created.id, { isNew: true })
      void refreshConversations()
      return created.id
    } catch (error) {
      if (!controller.signal.aborted) setListError(errorMessage(error, '新建会话失败。'))
      return null
    } finally {
      if (!controller.signal.aborted) {
        createRequest.current = null
        setCreating(false)
      }
    }
  }

  async function send(context: AgentChatRequest['context'], filename: string | null) {
    const message = draft.trim()
    if (!message || message.length > MAX_MESSAGE_LENGTH || sendRequest.current || createRequest.current) return
    const controller = new AbortController()
    sendRequest.current = controller
    setPending(true)
    try {
      const conversation = currentId.current ?? await startConversation()
      if (!conversation || controller.signal.aborted) return

      const version = viewVersion.current
      const id = --nextOptimisticId.current
      const request = { message, context, conversation_id: conversation }
      setDraft('')
      setTurns((previous) => [...previous, { id, request, filename, outcome: { status: 'pending' } }])

      let outcome: TurnOutcome
      try {
        const response = await sendAgentMessage(request, controller.signal)
        outcome = { status: 'answered', response }
      } catch (error) {
        outcome = {
          status: 'failed', message: errorMessage(error, '消息发送失败，请稍后重试。'),
          code: error instanceof ApiError ? error.code : undefined,
        }
      }
      if (controller.signal.aborted) return
      if (viewVersion.current === version) {
        setTurns((previous) => previous.map((turn) => turn.id === id ? { ...turn, outcome } : turn))
      } else if (currentId.current === conversation) {
        // 用户切回了原会话，从 SQLite 重新读取后台刚完成的轮次。
        void loadHistory(conversation)
      }
      void refreshConversations()
    } finally {
      if (!controller.signal.aborted) {
        sendRequest.current = null
        setPending(false)
      }
    }
  }

  return (
    <ChatSessionContext.Provider value={{
      conversations, conversationId, listing, creating, listError, refreshConversations,
      newConversation: () => { void startConversation() },
      selectConversation: (id) => {
        if (id !== currentId.current && !createRequest.current) openConversation(id)
      },
      turns, historyLoading, historyError, hasOlder: nextBefore !== null,
      loadOlder: () => {
        if (currentId.current && nextBefore !== null) void loadHistory(currentId.current, nextBefore)
      },
      retryHistory: () => { if (currentId.current) void loadHistory(currentId.current) },
      draft, setDraft, pending, send,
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
