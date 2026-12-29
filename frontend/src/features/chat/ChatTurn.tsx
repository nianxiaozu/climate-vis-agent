import { memo, useEffect, useRef, useState } from 'react'
import { Alert } from 'antd'
import Markdown from 'react-markdown'
import remarkGfm from 'remark-gfm'

import type { AgentPlotResult, AgentPlotSelection, AgentToolCall, AgentToolResult } from '../../api/types'
import { AppButton } from '../../components/common/AppButton'
import { PreprocessResult } from '../workspace/preprocess/PreprocessResult'
import { PeriodResult, PowerSpectrumResult, WaveletResult } from '../workspace/timeseries/AnalysisResults'
import { VariablePreviewPlot } from '../workspace/WorkspaceResultView'
import workspaceStyles from '../workspace/workspace.module.css'
import type { ChatTurn } from './ChatSessionContext'
import type { ChatContent } from './chatProgress'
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

const markdownPlugins = [remarkGfm]

function MessageBody({ children }: { children: string }) {
  return (
    <div className={styles.messageBody}>
      <Markdown remarkPlugins={markdownPlugins} skipHtml>{children}</Markdown>
    </div>
  )
}

const ToolCallCard = memo(function ToolCallCard({ call, result, checkpoint, turnId, live, running, interrupted }: {
  call: AgentToolCall
  result: AgentToolResult | undefined
  checkpoint: AgentPlotSelection | undefined
  turnId: number
  live: boolean
  running: boolean
  interrupted: boolean
}) {
  const [open, setOpen] = useState(Boolean(checkpoint || (live && result && result.tool !== 'inspect_dataset')))
  const [hasOpened, setHasOpened] = useState(open)
  const previous = useRef({ result, checkpoint })
  useEffect(() => {
    if ((checkpoint && !previous.current.checkpoint)
      || (live && result && result !== previous.current.result && result.tool !== 'inspect_dataset')) {
      setOpen(true)
      setHasOpened(true)
    }
    previous.current = { result, checkpoint }
  }, [checkpoint, result, live])
  const chained = result && 'input_result_id' in result ? result.input_result_id : null
  const averaged = result && 'selection' in result && 'reduce_dims' in result.selection
    ? result.selection.reduce_dims : undefined
  const label = TOOL_LABELS[call.name] ?? call.name

  return (
    <details className={styles.toolCall} open={open} onToggle={(event) => {
      const next = event.currentTarget.open
      setOpen(next)
      if (next) setHasOpened(true)
    }}>
      <summary>
        <span>{label}</span>
        <span className={call.error || interrupted ? styles.toolError : running ? styles.toolRunning : styles.muted}>
          {interrupted ? '已中断' : running ? '运行中…'
            : `${call.error ? '失败' : checkpoint ? '等待映射' : '完成'} · ${call.duration_ms} ms`}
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
        {chained && <p>输入结果编号 <code>{chained}</code></p>}
        {!!averaged?.length && <p>对 {averaged.join('、')} 等权平均</p>}
        <p className={styles.muted}><code>{call.name}</code> · <code>{call.id}</code></p>
        {Object.keys(call.arguments).length > 0 && <pre>{JSON.stringify(call.arguments, null, 2)}</pre>}
      </div>
      {hasOpened && (checkpoint || (result && result.tool !== 'inspect_dataset')) && (
        <div className={styles.toolView}>
          {checkpoint && <PlotMappingForm plot={checkpoint} turnId={turnId} plotLabel={label} />}
          {result && <ToolResultView result={result} turnId={turnId} />}
        </div>
      )}
    </details>
  )
})

function ToolCalls({ response, turnId, live, runningIds, failed }: {
  response: ChatContent; turnId: number; live: boolean; runningIds: string[]; failed: boolean
}) {
  const results = new Map(response.results.map((result) => [result.tool_call_id, result]))
  const checkpoints = new Map(response.plot_checkpoints?.map((checkpoint) => [checkpoint.tool_call_id, checkpoint]))
  return (
    <section className={styles.tools} aria-label="工具调用记录">
      <h3>工具调用记录</h3>
      {response.tool_calls.map((call) => (
        <ToolCallCard key={call.id} call={call} result={results.get(call.id)}
          checkpoint={checkpoints.get(call.id)} turnId={turnId} live={live}
          running={live && runningIds.includes(call.id)} interrupted={failed && runningIds.includes(call.id)} />
      ))}
    </section>
  )
}

function ToolResultView({ result, turnId }: { result: AgentToolResult; turnId: number }) {
  switch (result.tool) {
    case 'identify_period':
      return <PeriodResult result={result.data} />
    case 'power_spectrum':
      return <PowerSpectrumResult result={result.data} periodRange={result.period_range} />
    case 'wavelet_analysis':
      return <WaveletResult result={result.data} periodRange={result.period_range} />
    case 'preview_preprocessing': {
      const { time = null, lat = null, lon = null } = result.data.dimensions
      return <PreprocessResult result={result.data} mapping={{ time, lat, lon }} numeric showOperations />
    }
    case 'plot_time_series':
    case 'plot_spatial_field':
      return <ChatPlot result={result} turnId={turnId} />
    default:
      return null
  }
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

function ReasoningSummary({ text, live }: { text: string; live: boolean }) {
  const [open, setOpen] = useState(live)
  return (
    <details className={styles.reasoning} open={open} onToggle={(event) => setOpen(event.currentTarget.open)}>
      <summary>思考摘要</summary>
      <MessageBody>{text}</MessageBody>
    </details>
  )
}

export const ChatTurnView = memo(function ChatTurnView({ turn }: { turn: ChatTurn }) {
  const { request, outcome, progress } = turn
  const { selection } = request.context
  const source = [turn.filename, selection?.variable, selection?.time_range?.join(' – ')].filter(Boolean).join(' · ')
  const reduced = selection?.reduce_dims
  const response = outcome.status === 'answered' ? outcome.response : undefined
  const content = progress?.content ?? response
  const live = outcome.status === 'pending' || (outcome.status === 'answered' && Boolean(progress))
  const summary = content?.reasoning_summary?.trim()

  return (
    <li className={styles.turn}>
      <div className={`${styles.messageRow} ${styles.userMessage}`}>
        <img className={styles.avatar} src={`${import.meta.env.BASE_URL}user-icon.svg`} alt="" />
        <div className={styles.messageContent}>
          <div className={styles.messageMeta}>
            <strong>你</strong>
            {source && <span>{source}</span>}
            {!!reduced?.length && <span>时序分析前等权平均 {reduced.join('、')}</span>}
          </div>
          <MessageBody>{request.message}</MessageBody>
        </div>
      </div>
      <div className={styles.messageRow}>
        <img className={styles.avatar} src={`${import.meta.env.BASE_URL}agent-icon.svg`} alt="" />
        <div className={styles.messageContent}>
          <div className={styles.messageMeta}><strong>Climate Agent</strong></div>
          {summary && <ReasoningSummary text={summary} live={live} />}
          {content?.answer && <MessageBody>{content.answer}</MessageBody>}
          {response?.status === 'limit_reached' && <p className={styles.limit}>已达到本轮工具调用上限</p>}
          {content && content.tool_calls.length > 0 && <ToolCalls response={content} turnId={turn.id} live={live}
            runningIds={progress?.runningIds ?? []} failed={outcome.status === 'failed'} />}
          {outcome.status === 'pending' && <p className={styles.muted} role="status">{
            content?.answer || content?.tool_calls.length ? 'Agent 正在处理…' : '正在等待 Agent 回复…'
          }</p>}
          {outcome.status === 'failed' && <Alert type="error" showIcon title={outcome.message}
            description={outcome.code && <code>{outcome.code}</code>} />}
        </div>
      </div>
    </li>
  )
})
