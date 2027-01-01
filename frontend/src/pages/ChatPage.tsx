import { PlusOutlined } from '@ant-design/icons'
import { useEffect, useLayoutEffect, useRef } from 'react'

import { AppButton } from '../components/common/AppButton'
import { ChatComposer } from '../features/chat/ChatComposer'
import { useChatData } from '../features/chat/ChatDataContext'
import { ChatEmptyState } from '../features/chat/ChatEmptyState'
import { ChatHistoryRail } from '../features/chat/ChatHistoryRail'
import { useChatSession } from '../features/chat/ChatSessionContext'
import { ChatTurnView, chatTurnId } from '../features/chat/ChatTurn'
import { useDatasetSession } from '../features/workspace/DatasetSessionContext'
import styles from '../features/chat/chat.module.css'

export function ChatPage() {
  const { phase, isDeleting, openDatasetPicker } = useDatasetSession()
  const { activeId, entries, controls } = useChatData()
  const dataset = entries.find((entry) => entry.dataset.dataset_id === activeId)?.dataset
  const current = activeId ? controls[activeId] : undefined
  const analysis = current?.analysis
  const selectedVariable = analysis?.selectedVariable
  const selection = analysis?.selectionResult.selection ?? null
  const {
    turns, send, pending, conversationId, listing,
    historyLoading, historyError, hasOlder, loadOlder, retryHistory,
  } = useChatSession()
  const surface = useRef<HTMLElement>(null)
  const messages = useRef<HTMLDivElement>(null)
  const turnList = useRef<HTMLOListElement>(null)
  const composer = useRef<HTMLFormElement>(null)
  const stickToBottom = useRef(true)
  const blockedReason = phase !== 'idle' || isDeleting ? '请等待当前数据集操作完成。'
    : activeId && (!current || current.loading) ? '正在读取数据集结构。'
    : current?.error ? '请在数据上下文中重试读取，或切换数据集。'
    : analysis?.mappingLoading ? '正在读取维度映射。'
    : selectedVariable && !selection ? `请在数据上下文中修正设置。${analysis.selectionResult.errors.join(' ')}`
    : historyLoading === 'latest' || (!conversationId && listing) ? '正在读取会话。' : null

  const lastTurn = turns.at(-1)
  const lastKey = lastTurn?.localId ?? lastTurn?.id
  useEffect(() => {
    stickToBottom.current = true
  }, [conversationId, lastKey])
  useEffect(() => {
    if (stickToBottom.current && messages.current) messages.current.scrollTop = messages.current.scrollHeight
  }, [lastTurn])

  useLayoutEffect(() => {
    const panel = surface.current
    const form = composer.current
    const log = messages.current
    if (!panel || !form || !log) return

    const reserveSpace = () => {
      panel.style.setProperty('--composer-height', `${form.offsetHeight}px`)
      if (stickToBottom.current) log.scrollTop = log.scrollHeight
    }

    reserveSpace()
    const observer = new ResizeObserver(reserveSpace)
    observer.observe(form)
    return () => observer.disconnect()
  }, [])

  function sendMessage() {
    const references = entries.flatMap(({ dataset: item }) => {
      if (item.dataset_id === activeId) return []
      return [{
        dataset_id: item.dataset_id,
        selection: controls[item.dataset_id]?.analysis.selectionResult.selection ?? null,
      }]
    })
    send({
      dataset_id: dataset?.dataset_id ?? null,
      selection,
      ...(references.length > 0 && { reference_datasets: references }),
    }, dataset?.filename ?? null)
  }

  return (
    <div className={styles.page}>
      <header className={styles.pageHeader}>
        <h1>Climate Agent</h1>
        <div className={styles.contextChips}>
          {dataset ? (
            <div className={styles.contextChip}>
              <span className={styles.contextChipLabel}>当前数据集</span>
              <span className={styles.contextChipValue} title={dataset.filename}>{dataset.filename}</span>
            </div>
          ) : (
            <AppButton size="small" icon={<PlusOutlined />} aria-haspopup="dialog"
              disabled={phase !== 'idle' || isDeleting} onClick={openDatasetPicker}>选择数据集</AppButton>
          )}
          {dataset && <div className={styles.contextChip}>
            <span className={styles.contextChipLabel}>当前变量</span>
            <span className={styles.contextChipValue} title={selectedVariable?.name}>{selectedVariable?.name ?? '未选择'}</span>
          </div>}
        </div>
      </header>

      <section
        className={styles.chatSurface}
        ref={surface}
        aria-label="Climate Agent 对话区域"
      >
        <div
          className={styles.messages}
          ref={messages}
          onScroll={({ currentTarget }) => {
            stickToBottom.current = currentTarget.scrollHeight - currentTarget.scrollTop - currentTarget.clientHeight < 64
          }}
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
            <ol className={styles.turns} ref={turnList}>
              {turns.map((turn) => <ChatTurnView key={chatTurnId(turn)} turn={turn} />)}
            </ol>
          ) : !historyLoading && !historyError && <ChatEmptyState hasDataset={Boolean(dataset)} />}
        </div>

        {turns.length > 0 && (
          <ChatHistoryRail key={conversationId} turns={turns} messagesRef={messages} turnListRef={turnList}
            hasOlder={hasOlder} loadingOlder={historyLoading === 'older'} onLoadOlder={loadOlder} />
        )}
        <ChatComposer ref={composer} onSend={sendMessage} blockedReason={blockedReason} />
      </section>
    </div>
  )
}
