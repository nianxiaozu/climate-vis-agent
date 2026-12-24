import { ChatComposerPlaceholder } from '../features/chat/ChatComposerPlaceholder'
import { ChatEmptyState } from '../features/chat/ChatEmptyState'
import { useDatasetSession } from '../features/workspace/DatasetSessionContext'
import styles from '../features/chat/chat.module.css'

export function ChatPage() {
  const { dataset } = useDatasetSession()

  return (
    <div className={styles.page}>
      <header className={styles.pageHeader}>
        <h1>Climate Agent</h1>
        <div className={styles.contextChip}>
          <span className={styles.contextChipLabel}>当前数据集</span>
          <span className={styles.contextChipValue}>
            {dataset ? dataset.filename : '未选择'}
          </span>
        </div>
      </header>

      <section
        className={styles.chatSurface}
        aria-label="Climate Agent 对话区域"
      >
        <div
          className={styles.messages}
          role="log"
          aria-label="聊天消息"
        >
          <ChatEmptyState />
        </div>

        <ChatComposerPlaceholder />
      </section>
    </div>
  )
}
