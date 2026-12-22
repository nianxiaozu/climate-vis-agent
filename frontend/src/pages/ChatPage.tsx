import { FeatureStatusTag } from '../components/common/FeatureStatusTag'
import { ChatComposerPlaceholder } from '../features/chat/ChatComposerPlaceholder'
import { ChatEmptyState } from '../features/chat/ChatEmptyState'
import { useDatasetSession } from '../features/workspace/DatasetSessionContext'
import styles from '../features/chat/chat.module.css'

const RESERVED_CHAT_AREAS = [
  '工具执行记录',
  '分析结果与摘要',
  'ECharts 图表结果',
  '结果来源与导出',
]

export function ChatPage() {
  const { dataset } = useDatasetSession()

  return (
    <div className={styles.page}>
      <header className={styles.pageHeader}>
        <div>
          <h1>Climate Agent</h1>
          <p className={styles.pageDescription}>
            独立的对话工作区，用于通过自然语言调用受控分析工具。
          </p>
        </div>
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

        <div className={styles.reservedRow} aria-label="后续功能预留">
          <span className={styles.reservedLabel}>后续功能</span>
          {RESERVED_CHAT_AREAS.map((area) => (
            <span className={styles.reservedItem} key={area}>
              {area}
              <FeatureStatusTag status="planned" />
            </span>
          ))}
        </div>

        <ChatComposerPlaceholder />
      </section>
    </div>
  )
}
