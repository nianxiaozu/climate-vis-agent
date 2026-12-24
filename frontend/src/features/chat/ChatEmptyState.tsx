import { MessageOutlined } from '@ant-design/icons'

import { FeatureStatusTag } from '../../components/common/FeatureStatusTag'
import styles from './chat.module.css'

export function ChatEmptyState() {
  return (
    <div className={styles.emptyChat}>
      <span className={styles.emptyChatIcon} aria-hidden="true">
        <MessageOutlined />
      </span>
      <div className={styles.emptyChatCopy}>
        <div className={styles.emptyChatTitleRow}>
          <h2>Agent 工作流尚未接入</h2>
          <FeatureStatusTag status="planned" />
        </div>
      </div>
    </div>
  )
}
