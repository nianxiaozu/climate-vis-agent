import { useEffect, useRef, useState } from 'react'

import { AppButton } from '../components/common/AppButton'
import { ChatComposer } from '../features/chat/ChatComposer'
import { ChatEmptyState } from '../features/chat/ChatEmptyState'
import { useChatSession } from '../features/chat/ChatSessionContext'
import { ChatTurnView } from '../features/chat/ChatTurn'
import { useDatasetSession } from '../features/workspace/DatasetSessionContext'
import { varyingDimensions } from '../features/workspace/dimensionMapping'
import { useWorkspaceAnalysis } from '../features/workspace/WorkspaceAnalysisContext'
import styles from '../features/chat/chat.module.css'

export function ChatPage() {
  const { dataset, phase, isDeleting } = useDatasetSession()
  const { selectedVariable, mappingLoading, selectionResult: { selection, errors } } = useWorkspaceAnalysis()
  const {
    turns, send, pending, conversationId, listing,
    historyLoading, historyError, hasOlder, loadOlder, retryHistory,
  } = useChatSession()
  const messages = useRef<HTMLDivElement>(null)
  const [averagedSelection, setAveragedSelection] = useState<string | null>(null)
  const timeDimension = selection?.dimensions.time
  const otherDimensions = selectedVariable && timeDimension
    ? varyingDimensions(selectedVariable).filter((dimension) => dimension !== timeDimension)
    : []
  const reductionKey = JSON.stringify([dataset?.dataset_id, selection?.variable, timeDimension, otherDimensions])
  const average = averagedSelection === reductionKey && otherDimensions.length > 0
  const blockedReason = phase !== 'idle' || isDeleting ? '请等待当前数据集操作完成。'
    : mappingLoading ? '正在读取维度映射。'
    : selectedVariable && !selection ? `请返回工作台修正选择。${errors.join(' ')}`
    : historyLoading === 'latest' || (!conversationId && listing) ? '正在读取会话。' : null

  const lastTurn = turns.at(-1)
  useEffect(() => {
    if (messages.current) messages.current.scrollTop = messages.current.scrollHeight
  }, [lastTurn])

  function sendMessage() {
    send({
      dataset_id: dataset?.dataset_id ?? null,
      selection: selection && average ? { ...selection, reduce_dims: otherDimensions } : selection,
    }, dataset?.filename ?? null)
  }

  return (
    <div className={styles.page}>
      <header className={styles.pageHeader}>
        <h1>Climate Agent</h1>
        <div className={styles.contextChips}>
          <div className={styles.contextChip}>
            <span className={styles.contextChipLabel}>当前数据集</span>
            <span className={styles.contextChipValue} title={dataset?.filename}>{dataset?.filename ?? '未选择'}</span>
          </div>
          {dataset && <div className={styles.contextChip}>
            <span className={styles.contextChipLabel}>当前变量</span>
            <span className={styles.contextChipValue} title={selectedVariable?.name}>{selectedVariable?.name ?? '未选择'}</span>
          </div>}
        </div>
      </header>

      <section
        className={styles.chatSurface}
        aria-label="Climate Agent 对话区域"
      >
        <div
          className={styles.messages}
          ref={messages}
          role="log"
          aria-label="聊天消息"
        >
          {historyLoading === 'latest' && <p className={styles.muted} role="status">正在读取会话历史…</p>}
          {historyError && (
            <div className={styles.historyStatus}>
              <p role="alert">{historyError}</p>
              <AppButton size="small" disabled={pending} onClick={retryHistory}>重试历史</AppButton>
            </div>
          )}
          {hasOlder && <div className={styles.historyStatus}>
            <AppButton size="small" variant="text" loading={historyLoading === 'older'} onClick={loadOlder}>
              加载更早消息
            </AppButton>
          </div>}
          {turns.length > 0 ? (
            <ol className={styles.turns}>
              {turns.map((turn) => <ChatTurnView key={turn.id} turn={turn} />)}
            </ol>
          ) : !historyLoading && !historyError && <ChatEmptyState />}
        </div>

        {otherDimensions.length > 0 && (
          <label className={styles.reduction}>
            <input type="checkbox" checked={average} disabled={pending}
              onChange={(event) => setAveragedSelection(event.target.checked ? reductionKey : null)} />
            <span>对 {otherDimensions.join('、')} 等权平均后进行时序分析</span>
          </label>
        )}
        <ChatComposer onSend={sendMessage} blockedReason={blockedReason} />
      </section>
    </div>
  )
}
