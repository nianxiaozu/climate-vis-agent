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
        <p>
          后续将在这里显示受控工具调用、ECharts 分析结果、摘要与数据来源。当前不展示模拟对话、工具记录或分析结果。
        </p>
      </div>
    </div>
  )
}
