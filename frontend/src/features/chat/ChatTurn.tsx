import { Alert } from 'antd'

import type { AgentChatResponse } from '../../api/types'
import { PeriodResult } from '../workspace/timeseries/AnalysisResults'
import type { ChatTurn } from './ChatSessionContext'
import styles from './chat.module.css'

const TOOL_LABELS: Record<string, string> = {
  inspect_dataset: '数据集检查',
  identify_period: '周期识别',
}

function ToolCalls({ calls, results }: { calls: AgentChatResponse['tool_calls']; results: AgentChatResponse['results'] }) {
  return (
    <section className={styles.tools} aria-label="工具调用记录">
      <h3>工具调用记录</h3>
      {calls.map((call) => {
        const result = results.find((item) => item.tool_call_id === call.id)
        return (
          <details key={call.id} className={styles.toolCall}>
            <summary>
              <span>{TOOL_LABELS[call.name] ?? call.name}</span>
              <span className={call.error ? styles.toolError : styles.muted}>
                {call.error ? '失败' : '完成'} · {call.duration_ms} ms
              </span>
            </summary>
            <div className={styles.toolDetails}>
              {call.error && <p className={styles.toolError}>{call.error.message} <code>{call.error.code}</code></p>}
              {result?.tool === 'inspect_dataset' && (
                <p>{result.data.filename} · {result.data.variable_count} 个变量 · {result.data.coordinate_count} 个坐标</p>
              )}
              <p className={styles.muted}><code>{call.name}</code> · <code>{call.id}</code></p>
              {Object.keys(call.arguments).length > 0 && <pre>{JSON.stringify(call.arguments, null, 2)}</pre>}
            </div>
          </details>
        )
      })}
    </section>
  )
}

export function ChatTurnView({ turn }: { turn: ChatTurn }) {
  const { request, outcome } = turn
  const { selection } = request.context
  const source = [turn.filename, selection?.variable, selection?.time_range?.join(' – ')].filter(Boolean).join(' · ')
  const reduced = selection?.reduce_dims

  return (
    <li className={styles.turn}>
      <div className={styles.userMessage}>
        <div className={styles.messageMeta}>
          <strong>你</strong>
          {source && <span>{source}</span>}
          {!!reduced?.length && <span>等权平均 {reduced.join('、')}</span>}
        </div>
        <p className={styles.messageBody}>{request.message}</p>
      </div>
      <div className={styles.agentMessage}>
        <div className={styles.messageMeta}><strong>Climate Agent</strong></div>
        {outcome.status === 'pending' && <p className={styles.muted} role="status">正在等待 Agent 回复…</p>}
        {outcome.status === 'failed' && <Alert type="error" showIcon title={outcome.message}
          description={outcome.code && <code>{outcome.code}</code>} />}
        {outcome.status === 'answered' && (
          <>
            <p className={styles.messageBody}>{outcome.response.answer}</p>
            {outcome.response.status === 'limit_reached' && <p className={styles.limit}>已达到本轮工具调用上限</p>}
            {outcome.response.tool_calls.length > 0 && <ToolCalls calls={outcome.response.tool_calls} results={outcome.response.results} />}
            {outcome.response.results.map((result) => result.tool === 'identify_period' && (
              <PeriodResult key={result.tool_call_id} result={result.data} />
            ))}
          </>
        )}
      </div>
    </li>
  )
}
