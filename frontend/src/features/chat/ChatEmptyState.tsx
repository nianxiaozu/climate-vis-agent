import { ArrowRightOutlined } from '@ant-design/icons'

import { useChatSession } from './ChatSessionContext'
import styles from './chat.module.css'

const DATASET_PROMPTS = [
  '绘制所选变量的时间序列',
  '绘制当前数据集的空间场',
  '识别所选变量的主要周期',
]

const GENERAL_PROMPTS = [
  '如何用 NetCDF 数据开始分析？',
  '什么时候适合使用小波分析？',
  '如何解读空间相关图？',
]

export function ChatEmptyState({ hasDataset }: { hasDataset: boolean }) {
  const { draft, setDraft, pending } = useChatSession()
  const prompts = hasDataset ? DATASET_PROMPTS : GENERAL_PROMPTS
  const editing = Boolean(draft.trim()) && !prompts.includes(draft)

  return (
    <div className={styles.emptyChat}>
      <img className={styles.emptyChatIcon} src={`${import.meta.env.BASE_URL}agent-icon.svg`} width={68} height={68} alt="" />
      <h2>开始对话</h2>
      <p>询问分析方法，或选择数据集后，让 Agent 绘图和计算。</p>
      <ul className={styles.exampleList} aria-label="示例问题">
        {prompts.map(prompt => (
          <li key={prompt}>
            <button type="button" aria-pressed={draft === prompt} disabled={pending || editing}
              onClick={() => setDraft(draft === prompt ? '' : prompt)}>
              {prompt}<ArrowRightOutlined aria-hidden="true" />
            </button>
          </li>
        ))}
      </ul>
    </div>
  )
}
