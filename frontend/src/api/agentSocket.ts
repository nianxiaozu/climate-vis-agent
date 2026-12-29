import { ApiError } from './client'
import type { AgentChatRequest, AgentChatResponse, AgentStreamEvent, AgentStreamProgress, ResumePlotRequest } from './types'

type ProgressListener = (event: AgentStreamProgress) => void
type Command = { type: 'chat'; request: AgentChatRequest }
  | { type: 'resume_plot'; conversation_id: string; turn_id: number; request: ResumePlotRequest }

interface PendingCommand {
  body: string
  receive: ProgressListener
  complete: (response: AgentChatResponse) => void
  fail: (error: unknown) => void
}

function connectionError() {
  return new ApiError('Agent 实时连接已断开。可刷新会话历史查看已保存的结果。', { status: 0, code: 'AGENT_SOCKET_ERROR' })
}

export function createAgentSocket() {
  let socket: WebSocket | null = null
  let pending: PendingCommand | null = null

  function disconnect(error: unknown) {
    const target = socket
    socket = null
    pending?.fail(error)
    if (target && target.readyState < WebSocket.CLOSING) target.close()
  }

  function send(target: WebSocket, command: PendingCommand) {
    try {
      target.send(command.body)
    } catch {
      disconnect(connectionError())
    }
  }

  function connect() {
    const url = new URL('/api/v1/agent/ws', window.location.href)
    url.protocol = url.protocol === 'https:' ? 'wss:' : 'ws:'
    const target = new WebSocket(url)
    socket = target
    target.onopen = () => {
      if (socket === target && pending) send(target, pending)
    }
    target.onerror = target.onclose = () => {
      if (socket === target) disconnect(connectionError())
    }
    target.onmessage = ({ data }) => {
      if (socket !== target || !pending) return
      try {
        const event = JSON.parse(data) as AgentStreamEvent
        switch (event.type) {
          case 'completed': pending.complete(event.response); break
          case 'error': pending.fail(new ApiError(event.error.message, {
            status: event.status, code: event.error.code, details: event.error.details,
          })); break
          case 'model_started':
          case 'answer_delta':
          case 'reasoning_delta':
          case 'tool_started':
          case 'tool_finished': pending.receive(event); break
          default: throw new Error('Unexpected Agent stream event')
        }
      } catch {
        disconnect(new ApiError('Agent 返回了无效的实时消息。', { status: 0, code: 'INVALID_RESPONSE' }))
      }
    }
    return target
  }

  function request(command: Command, signal: AbortSignal, receive: ProgressListener): Promise<AgentChatResponse> {
    if (signal.aborted) return Promise.reject(signal.reason)
    if (pending) return Promise.reject(new ApiError('请等待 Agent 完成当前操作。', { status: 409, code: 'CONVERSATION_BUSY' }))
    return new Promise((resolve, reject) => {
      const abort = () => disconnect(signal.reason)
      const timeout = window.setTimeout(() => {
        if (socket?.readyState === WebSocket.CONNECTING) disconnect(connectionError())
      }, 10_000)
      function finish() {
        pending = null
        window.clearTimeout(timeout)
        signal.removeEventListener('abort', abort)
      }
      pending = {
        body: JSON.stringify(command), receive,
        complete: (response) => { finish(); resolve(response) },
        fail: (error) => { finish(); reject(error) },
      }
      signal.addEventListener('abort', abort, { once: true })
      try {
        const target = socket && socket.readyState < WebSocket.CLOSING ? socket : connect()
        if (target.readyState === WebSocket.OPEN) send(target, pending)
      } catch {
        disconnect(connectionError())
      }
    })
  }

  return {
    chat: (body: AgentChatRequest, signal: AbortSignal, receive: ProgressListener) =>
      request({ type: 'chat', request: body }, signal, receive),
    resumePlot: (conversationId: string, turnId: number, body: ResumePlotRequest, signal: AbortSignal, receive: ProgressListener) =>
      request({ type: 'resume_plot', conversation_id: conversationId, turn_id: turnId, request: body }, signal, receive),
    close: () => disconnect(connectionError()),
  }
}
