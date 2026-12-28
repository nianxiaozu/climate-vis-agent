import { MessageOutlined } from '@ant-design/icons'

import styles from './chat.module.css'

export function ChatEmptyState() {
  return (
    <div className={styles.emptyChat}>
      <span className={styles.emptyChatIcon} aria-hidden="true">
        <MessageOutlined />
      </span>
      <div>
        <h2>开始对话</h2>
        <p>可以询问当前数据集的变量，或识别所选时间序列的周期。</p>
      </div>
    </div>
  )
}
