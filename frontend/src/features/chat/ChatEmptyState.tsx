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
        <p>可以绘制时间序列和空间场，或对所选变量计算功率谱、小波谱、识别周期及预览预处理。</p>
      </div>
    </div>
  )
}
