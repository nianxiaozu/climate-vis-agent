import { afterEach, beforeEach, expect, it, vi } from 'vitest'

import { createAgentSocket } from './agentSocket'
import type { AgentChatRequest, AgentChatResponse, AgentStreamEvent } from './types'

class TestSocket {
  static CONNECTING = 0
  static OPEN = 1
  static CLOSING = 2
  static instances: TestSocket[] = []

  readyState = TestSocket.CONNECTING
  sent: unknown[] = []
  onopen?: () => void
  onclose?: () => void
  onmessage?: (event: { data: string }) => void

  constructor(readonly url: URL) {
    TestSocket.instances.push(this)
  }

  open() {
    this.readyState = TestSocket.OPEN
    this.onopen?.()
  }

  send(data: string) {
    this.sent.push(JSON.parse(data))
  }

  event(event: AgentStreamEvent) {
    this.onmessage?.({ data: JSON.stringify(event) })
  }

  close() {
    this.readyState = 3
    this.onclose?.()
  }
}

const body: AgentChatRequest = { message: '检查数据', context: { dataset_id: null, selection: null } }
const response: AgentChatResponse = { status: 'completed', answer: '已检查。', tool_calls: [], results: [] }

beforeEach(() => {
  TestSocket.instances = []
  vi.stubGlobal('WebSocket', TestSocket)
})

afterEach(() => vi.unstubAllGlobals())

it('reuses a WebSocket for chat and plot confirmation', async () => {
  const client = createAgentSocket()
  const receive = vi.fn()
  const chat = client.chat(body, new AbortController().signal, receive)
  const [socket] = TestSocket.instances
  expect(socket.url.pathname).toBe('/api/v1/agent/ws')
  socket.open()
  expect(socket.sent).toEqual([{ type: 'chat', request: body }])
  socket.event({ type: 'answer_delta', text: '已检查' })
  expect(receive).toHaveBeenCalledWith({ type: 'answer_delta', text: '已检查' })
  socket.event({ type: 'completed', response })
  await expect(chat).resolves.toEqual(response)

  const mapping = { tool_call_id: 'line', dimensions: { time: 'year' } }
  const resumed = client.resumePlot('one', 1, mapping, new AbortController().signal, receive)
  expect(TestSocket.instances).toHaveLength(1)
  expect(socket.sent.at(-1)).toEqual({ type: 'resume_plot', conversation_id: 'one', turn_id: 1, request: mapping })
  socket.event({ type: 'completed', response })
  await expect(resumed).resolves.toEqual(response)
  client.close()
})

it('reports a broken connection and reconnects on the next command without replaying the first', async () => {
  const client = createAgentSocket()
  const first = client.chat(body, new AbortController().signal, vi.fn())
  const [broken] = TestSocket.instances
  broken.open()
  broken.close()
  await expect(first).rejects.toMatchObject({ code: 'AGENT_SOCKET_ERROR' })
  expect(TestSocket.instances).toHaveLength(1)

  const next = { ...body, message: '继续' }
  const second = client.chat(next, new AbortController().signal, vi.fn())
  const socket = TestSocket.instances[1]
  socket.open()
  expect(socket.sent).toEqual([{ type: 'chat', request: next }])
  socket.event({ type: 'error', status: 504, error: { code: 'MODEL_TIMEOUT', message: '等待模型响应超时。', details: {} } })
  await expect(second).rejects.toMatchObject({ code: 'MODEL_TIMEOUT', status: 504 })
  client.close()
})
