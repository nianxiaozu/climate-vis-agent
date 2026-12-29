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
        <p>选择数据集后，可以绘制时间序列或空间场，查看变量，或识别所选序列的周期。</p>
      </div>
    </div>
  )
}
