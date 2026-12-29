import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from 'react'
import { useLocation } from 'react-router-dom'

import {
  ApiError, deleteAgentConversation, getAgentConversationHistory, getAgentConversations,
} from '../../api/client'
import { createAgentSocket } from '../../api/agentSocket'
import type {
  AgentChatRequest, AgentChatResponse, AgentConversation, AgentConversationHistory, ResumePlotRequest,
} from '../../api/types'
import { archiveChatProgress, updateChatProgress, type ChatArchive, type ChatProgress } from './chatProgress'

type TurnOutcome =
  | { status: 'pending' }
  | { status: 'answered'; response: AgentChatResponse }
  | { status: 'failed'; message: string; code?: string }

export interface ChatTurn {
  id: number
  localId?: number
  request: AgentChatRequest
  filename: string | null
  outcome: TurnOutcome
  progress?: ChatProgress
  archive?: ChatArchive
  plotRevision?: number
}

interface ChatSessionValue {
  conversations: AgentConversation[]
  conversationId: string | null
  listing: boolean
  listError: string | null
  refreshConversations: () => void
  newConversation: () => void
  deleteConversation: (id: string) => Promise<void>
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
  resumePlot: (turnId: number, request: ResumePlotRequest) => Promise<void>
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
  const [connection] = useState(createAgentSocket)
  const [conversations, setConversations] = useState<AgentConversation[]>([])
  const [conversationId, setConversationId] = useState<string | null>(null)
  const [listing, setListing] = useState(false)
  const [listError, setListError] = useState<string | null>(null)
  const [turns, setTurns] = useState<ChatTurn[]>([])
  const [draft, setDraft] = useState('')
  const [pending, setPending] = useState(false)
  const [historyLoading, setHistoryLoading] = useState<'latest' | 'older' | null>(null)
  const [historyError, setHistoryError] = useState<string | null>(null)
  const [nextBefore, setNextBefore] = useState<number | null>(null)

  const initialListLoaded = useRef(false)
  const currentId = useRef<string | null>(null)
  const unsavedId = useRef<string | null>(null)
  const viewVersion = useRef(0)
  const nextOptimisticId = useRef(0)
  const listRequest = useRef<AbortController | null>(null)
  const historyRequest = useRef<AbortController | null>(null)
  const sendRequest = useRef<AbortController | null>(null)

  useEffect(() => () => {
    listRequest.current?.abort()
    historyRequest.current?.abort()
    sendRequest.current?.abort()
    connection.close()
  }, [connection])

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

  const openConversation = useCallback((id: string | null, keepDraft = false) => {
    historyRequest.current?.abort()
    currentId.current = id
    unsavedId.current = null
    viewVersion.current++
    setConversationId(id)
    setTurns([])
    setNextBefore(null)
    if (!keepDraft) setDraft('')
    setHistoryError(null)
    setHistoryLoading(null)
    if (id) {
      sessionStorage.setItem(SELECTION_KEY, id)
      void loadHistory(id)
    } else {
      sessionStorage.removeItem(SELECTION_KEY)
    }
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
      if (!initialListLoaded.current && viewVersion.current === 0 && !currentId.current && items.length) {
        const saved = sessionStorage.getItem(SELECTION_KEY)
        openConversation(items.find((item) => item.id === saved)?.id ?? items[0].id, true)
      }
      if (unsavedId.current && items.some((item) => item.id === unsavedId.current)) {
        sessionStorage.setItem(SELECTION_KEY, unsavedId.current)
        unsavedId.current = null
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

  async function deleteConversation(id: string) {
    try {
      await deleteAgentConversation(id)
    } catch (error) {
      if (!(error instanceof ApiError) || error.code !== 'CONVERSATION_NOT_FOUND') throw error
    }
    setConversations((previous) => previous.filter((item) => item.id !== id))
    if (currentId.current === id) openConversation(null)
    void refreshConversations()
  }

  function showProgress(turnId: number, version: number, progress: ChatProgress) {
    if (viewVersion.current !== version) return
    setTurns((previous) => previous.map((turn) => turn.id === turnId ? { ...turn, progress } : turn))
  }

  async function send(context: AgentChatRequest['context'], filename: string | null) {
    const message = draft.trim()
    if (!message || message.length > MAX_MESSAGE_LENGTH || sendRequest.current) return
    if (!currentId.current) {
      const id = crypto.randomUUID()
      currentId.current = id
      unsavedId.current = id
      setConversationId(id)
    }
    const conversation = currentId.current
    const request: AgentChatRequest = {
      message, context, conversation_id: conversation,
      ...(unsavedId.current === conversation && { create_conversation: true }),
    }
    const controller = new AbortController()
    sendRequest.current = controller
    setPending(true)
    try {
      const version = viewVersion.current
      const id = --nextOptimisticId.current
      setDraft('')
      setTurns((previous) => [...previous, { id, localId: id, request, filename, outcome: { status: 'pending' } }])

      let progress: ChatProgress | undefined
      let outcome: TurnOutcome
      try {
        const response = await connection.chat(request, controller.signal, (event) => {
          progress = updateChatProgress(progress, undefined, event)
          showProgress(id, version, progress)
        })
        outcome = { status: 'answered', response }
      } catch (error) {
        outcome = {
          status: 'failed', message: errorMessage(error, '消息发送失败，请稍后重试。'),
          code: error instanceof ApiError ? error.code : undefined,
        }
      }
      if (controller.signal.aborted) return
      const response = outcome.status === 'answered' ? outcome.response : undefined
      const archive = archiveChatProgress(progress, response)
      const savedId = response?.turn_id ?? id
      // 已成功写入的首轮不依赖列表刷新来确认。失败或断线时结合服务器列表核对。
      if (outcome.status === 'answered' && unsavedId.current === conversation) {
        sessionStorage.setItem(SELECTION_KEY, conversation)
        unsavedId.current = null
      }
      if (viewVersion.current === version) {
        setTurns((previous) => previous.map((turn) => turn.id === id ? {
          ...turn, id: savedId, outcome, archive, progress: outcome.status === 'failed' ? progress : undefined,
        } : turn))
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

  async function resumePlot(turnId: number, request: ResumePlotRequest) {
    const conversation = currentId.current
    if (!conversation || sendRequest.current || historyRequest.current) return

    const version = viewVersion.current
    const controller = new AbortController()
    sendRequest.current = controller
    setPending(true)
    const outcome = turns.find((turn) => turn.id === turnId)?.outcome
    const base = outcome?.status === 'answered' ? outcome.response : undefined
    let progress: ChatProgress | undefined
    try {
      const response = await connection.resumePlot(conversation, turnId, request, controller.signal,
        (event) => {
          progress = updateChatProgress(progress, base, event)
          showProgress(turnId, version, progress)
        })
      if (controller.signal.aborted) return
      if (viewVersion.current === version) {
        setTurns((previous) => previous.map((turn) => turn.id === turnId
          ? { ...turn, outcome: { status: 'answered', response }, progress: undefined, plotRevision: (turn.plotRevision ?? 0) + 1 }
          : turn))
      } else if (currentId.current === conversation) {
        void loadHistory(conversation)
      }
      void refreshConversations()
    } catch (error) {
      if (viewVersion.current === version && !controller.signal.aborted) {
        setTurns((previous) => previous.map((turn) => turn.id === turnId ? { ...turn, progress: undefined } : turn))
      }
      throw error
    } finally {
      if (!controller.signal.aborted) {
        sendRequest.current = null
        setPending(false)
      }
    }
  }

  return (
    <ChatSessionContext.Provider value={{
      conversations, conversationId, listing, listError, refreshConversations, deleteConversation,
      newConversation: () => openConversation(null),
      selectConversation: (id) => {
        if (id !== currentId.current) openConversation(id)
      },
      turns, historyLoading, historyError, hasOlder: nextBefore !== null,
      loadOlder: () => {
        if (currentId.current && nextBefore !== null) void loadHistory(currentId.current, nextBefore)
      },
      retryHistory: () => { if (currentId.current) void loadHistory(currentId.current) },
      draft, setDraft, pending, send, resumePlot,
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
