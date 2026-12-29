import type { AgentChatResponse, AgentStreamProgress } from '../../api/types'

export type ChatContent = Pick<AgentChatResponse, 'answer' | 'reasoning_summary' | 'tool_calls' | 'results' | 'plot_checkpoints'>

export interface ChatProgress {
  content: ChatContent
  runningIds: string[]
}

function replaceById<T>(items: T[], item: T, matches: (item: T) => boolean) {
  return items.some(matches) ? items.map((existing) => matches(existing) ? item : existing) : [...items, item]
}

export function updateChatProgress(progress: ChatProgress | undefined, response: ChatContent | undefined, event: AgentStreamProgress): ChatProgress {
  const { content, runningIds } = progress ?? {
    content: response ?? { answer: '', tool_calls: [], results: [] },
    runningIds: [],
  }
  switch (event.type) {
    case 'model_started':
      return {
        runningIds,
        content: { ...content, answer: '', reasoning_summary: content.reasoning_summary ? `${content.reasoning_summary.trimEnd()}\n\n` : '' },
      }
    case 'answer_delta':
      return { runningIds, content: { ...content, answer: content.answer + event.text } }
    case 'reasoning_delta':
      return { runningIds, content: { ...content, reasoning_summary: (content.reasoning_summary ?? '') + event.text } }
    case 'tool_started':
      return {
        runningIds: [...runningIds, event.call.id],
        content: { ...content, tool_calls: replaceById(content.tool_calls, event.call, (call) => call.id === event.call.id) },
      }
    case 'tool_finished': {
      const matches = (item: { tool_call_id: string }) => item.tool_call_id === event.call.id
      const checkpoints = content.plot_checkpoints ?? []
      return {
        runningIds: runningIds.filter((id) => id !== event.call.id),
        content: {
          ...content,
          tool_calls: replaceById(content.tool_calls, event.call, (call) => call.id === event.call.id),
          results: event.result ? replaceById(content.results, event.result, matches) : content.results,
          plot_checkpoints: event.checkpoint ? replaceById(checkpoints, event.checkpoint, matches) : checkpoints.filter((item) => !matches(item)),
        },
      }
    }
  }
}
