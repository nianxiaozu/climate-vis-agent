import styles from './chat.module.css'

export function ChatEmptyState() {
  return (
    <div className={`${styles.messageRow} ${styles.emptyChat}`}>
      <img className={styles.avatar} src={`${import.meta.env.BASE_URL}agent-icon.svg`} alt="" />
      <div className={styles.messageContent}>
        <div className={styles.messageMeta}><strong>Climate Agent</strong></div>
        <div className={styles.messageBody}>
          <h2>开始对话</h2>
          <p>可以绘制时间序列和空间场，或对所选变量计算功率谱、小波谱、识别周期及预览预处理。</p>
        </div>
      </div>
    </div>
  )
}
