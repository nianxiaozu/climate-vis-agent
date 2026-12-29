import { useState } from 'react'
import { Alert } from 'antd'

import type { AgentChatResponse, AgentPlotResult } from '../../api/types'
import { AppButton } from '../../components/common/AppButton'
import { PreprocessResult } from '../workspace/preprocess/PreprocessResult'
import { PeriodResult, PowerSpectrumResult, WaveletResult } from '../workspace/timeseries/AnalysisResults'
import { VariablePreviewPlot } from '../workspace/WorkspaceResultView'
import workspaceStyles from '../workspace/workspace.module.css'
import type { ChatTurn } from './ChatSessionContext'
import { PlotMappingForm } from './PlotMappingForm'
import styles from './chat.module.css'

const TOOL_LABELS: Record<string, string> = {
  inspect_dataset: '数据集检查',
  identify_period: '周期识别',
  power_spectrum: '计算功率谱',
  wavelet_analysis: '小波分析',
  preview_preprocessing: '预处理预览',
  plot_time_series: '绘制时间序列',
  plot_spatial_field: '绘制空间场',
}

function ToolCalls({ tool_calls, results, plot_checkpoints }: AgentChatResponse) {
  return (
    <section className={styles.tools} aria-label="工具调用记录">
      <h3>工具调用记录</h3>
      {tool_calls.map((call) => {
        const result = results.find((item) => item.tool_call_id === call.id)
        const chained = result && 'input_result_id' in result && result.input_result_id ? result : null
        const averaged = result && 'selection' in result && 'reduce_dims' in result.selection
          ? result.selection.reduce_dims : undefined
        const waiting = plot_checkpoints?.some((item) => item.tool_call_id === call.id)
        return (
          <details key={call.id} className={styles.toolCall}>
            <summary>
              <span>{TOOL_LABELS[call.name] ?? call.name}</span>
              <span className={call.error ? styles.toolError : styles.muted}>
                {call.error ? '失败' : waiting ? '等待映射' : '完成'} · {call.duration_ms} ms
                {chained && ' · 使用预处理结果'}
              </span>
            </summary>
            <div className={styles.toolDetails}>
              {call.error && <p className={styles.toolError}>{call.error.message} <code>{call.error.code}</code></p>}
              {result?.tool === 'inspect_dataset' && (
                <p>{result.data.filename} · {result.data.variable_count} 个变量 · {result.data.coordinate_count} 个坐标</p>
              )}
              {result?.tool === 'preview_preprocessing' && result.result_id && (
                <p>预处理结果编号 <code>{result.result_id}</code></p>
              )}
              {chained && <p>输入结果编号 <code>{chained.input_result_id}</code></p>}
              {!!averaged?.length && <p>对 {averaged.join('、')} 等权平均</p>}
              <p className={styles.muted}><code>{call.name}</code> · <code>{call.id}</code></p>
              {Object.keys(call.arguments).length > 0 && <pre>{JSON.stringify(call.arguments, null, 2)}</pre>}
            </div>
          </details>
        )
      })}
    </section>
  )
}

function ChatPlot({ result, turnId }: { result: AgentPlotResult; turnId: number }) {
  const [editing, setEditing] = useState(false)
  const { time = null, lat = null, lon = null } = result.data.dimensions
  const label = result.tool === 'plot_time_series' ? '时间序列' : '空间场'
  if (editing) {
    return <PlotMappingForm plot={result} turnId={turnId} plotLabel={label} onClose={() => setEditing(false)} />
  }
  return (
    <section aria-label={label} className={`${workspaceStyles.chartPanel} ${styles.plot}`}>
      <VariablePreviewPlot data={result.data} mapping={{ time, lat, lon }}
        reduceDims={result.selection.reduce_dims} plotLabel={label} />
      {turnId > 0 && Object.keys(result.dimension_options ?? {}).length > 0 && (
        <div><AppButton size="small" onClick={() => setEditing(true)}>修改维度映射</AppButton></div>
      )}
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
          {!!reduced?.length && <span>时序分析前等权平均 {reduced.join('、')}</span>}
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
            {outcome.response.tool_calls.length > 0 && <ToolCalls {...outcome.response} />}
            {outcome.response.plot_checkpoints?.map((checkpoint) => (
              <PlotMappingForm key={checkpoint.tool_call_id} plot={checkpoint} turnId={turn.id}
                plotLabel={TOOL_LABELS[checkpoint.tool]} />
            ))}
            {outcome.response.results.map((result) => {
              switch (result.tool) {
                case 'identify_period':
                  return <PeriodResult key={result.tool_call_id} result={result.data} />
                case 'power_spectrum':
                  return <PowerSpectrumResult key={result.tool_call_id} result={result.data} periodRange={result.period_range} />
                case 'wavelet_analysis':
                  return <WaveletResult key={result.tool_call_id} result={result.data} periodRange={result.period_range} />
                case 'preview_preprocessing': {
                  const { time = null, lat = null, lon = null } = result.data.dimensions
                  return <PreprocessResult key={result.tool_call_id} result={result.data}
                    mapping={{ time, lat, lon }} numeric showOperations />
                }
                case 'plot_time_series':
                case 'plot_spatial_field':
                  return <ChatPlot key={result.tool_call_id} result={result} turnId={turn.id} />
                default:
                  return null
              }
            })}
          </>
        )}
      </div>
    </li>
  )
}
