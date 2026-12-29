import type { AgentChatResponse, AgentStreamProgress, ChatTimelineEntry } from '../../api/types'

export type ChatContent = Pick<AgentChatResponse, 'answer' | 'reasoning_summary' | 'timeline' | 'tool_calls' | 'results' | 'plot_checkpoints'>

export interface ChatProgress {
  content: ChatContent
  runningIds: string[]
  timeline: ChatTimelineEntry[]
}

export interface ChatArchive {
  timeline: ChatTimelineEntry[]
  reasoningSummary?: string
}

export function archiveChatProgress(progress: ChatProgress | undefined, response?: ChatContent): ChatArchive | undefined {
  if (!progress) return undefined
  const lastAnswer = progress.content.answer.trim()
  const timeline = response?.timeline ? [] : (lastAnswer && !response?.answer.trim().startsWith(lastAnswer)
    ? finishReply(progress).timeline : progress.timeline)
  const summary = progress.content.reasoning_summary?.trim()
  const reasoningSummary = summary && !response?.reasoning_summary?.includes(summary) ? summary : undefined
  return timeline.length || reasoningSummary ? { timeline, reasoningSummary } : undefined
}

function finishReply(progress: ChatProgress): ChatProgress {
  const text = progress.content.answer.trim()
  return {
    ...progress,
    content: { ...progress.content, answer: '' },
    timeline: text ? [...progress.timeline, { type: 'reply', text }] : progress.timeline,
  }
}

function recordToolPosition(progress: ChatProgress, id: string): ChatProgress {
  if (progress.timeline.some((entry) => entry.type === 'tool' && entry.id === id)) return progress
  const next = finishReply(progress)
  return { ...next, timeline: [...next.timeline, { type: 'tool', id }] }
}

function replaceById<T>(items: T[], item: T, matches: (item: T) => boolean) {
  return items.some(matches) ? items.map((existing) => matches(existing) ? item : existing) : [...items, item]
}

export function updateChatProgress(progress: ChatProgress | undefined, response: ChatContent | undefined, event: AgentStreamProgress): ChatProgress {
  const previous: ChatProgress = progress ?? {
    content: response ?? { answer: '', tool_calls: [], results: [] },
    runningIds: [],
    timeline: response?.timeline ?? response?.tool_calls.map((call) => ({ type: 'tool', id: call.id })) ?? [],
  }
  const { content, runningIds } = previous
  switch (event.type) {
    case 'model_started': {
      const next = finishReply(previous)
      return {
        ...next,
        content: { ...next.content, reasoning_summary: content.reasoning_summary ? `${content.reasoning_summary.trimEnd()}\n\n` : '' },
      }
    }
    case 'answer_delta':
      return { ...previous, content: { ...content, answer: content.answer + event.text } }
    case 'reasoning_delta':
      return { ...previous, content: { ...content, reasoning_summary: (content.reasoning_summary ?? '') + event.text } }
    case 'tool_started': {
      const next = recordToolPosition(previous, event.call.id)
      return {
        ...next,
        runningIds: [...runningIds, event.call.id],
        content: { ...next.content, tool_calls: replaceById(content.tool_calls, event.call, (call) => call.id === event.call.id) },
      }
    }
    case 'tool_finished': {
      const next = recordToolPosition(previous, event.call.id)
      const matches = (item: { tool_call_id: string }) => item.tool_call_id === event.call.id
      const checkpoints = content.plot_checkpoints ?? []
      return {
        ...next,
        runningIds: runningIds.filter((id) => id !== event.call.id),
        content: {
          ...next.content,
          tool_calls: replaceById(content.tool_calls, event.call, (call) => call.id === event.call.id),
          results: event.result ? replaceById(content.results, event.result, matches) : content.results,
          plot_checkpoints: event.checkpoint ? replaceById(checkpoints, event.checkpoint, matches) : checkpoints.filter((item) => !matches(item)),
        },
      }
    }
  }
}
