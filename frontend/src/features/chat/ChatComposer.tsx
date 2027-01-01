import { ArrowUpOutlined } from '@ant-design/icons'
import { Input } from 'antd'
import { useId, useRef, type Ref } from 'react'

import { AppButton } from '../../components/common/AppButton'
import { MAX_MESSAGE_LENGTH, useChatSession } from './ChatSessionContext'
import styles from './chat.module.css'

export function ChatComposer({ ref, onSend, blockedReason }: {
  ref: Ref<HTMLFormElement>
  onSend: () => void
  blockedReason: string | null
}) {
  const { draft, setDraft, pending } = useChatSession()
  const disabled = pending || Boolean(blockedReason) || !draft.trim()
  const id = useId()
  const composing = useRef(false)

  function submitDraft() {
    if (!disabled) onSend()
  }

  return (
    <form ref={ref} className={styles.composerArea} onSubmit={(event) => {
      event.preventDefault()
      submitDraft()
    }}>
      {blockedReason && <p className={styles.composerHint} id={`${id}-blocked`}>{blockedReason}</p>}
      <div className={styles.composerBox}>
        <Input.TextArea
          className={styles.composerInput}
          autoSize={{ minRows: 1, maxRows: 6 }}
          variant="borderless"
          placeholder="输入消息…"
          aria-label="消息输入"
          aria-describedby={blockedReason ? `${id}-blocked ${id}-shortcuts` : `${id}-shortcuts`}
          enterKeyHint="send"
          maxLength={MAX_MESSAGE_LENGTH}
          value={draft}
          onChange={(event) => setDraft(event.target.value)}
          onCompositionStart={() => { composing.current = true }}
          onCompositionEnd={() => { composing.current = false }}
          onKeyDown={(event) => {
            if (
              event.key !== 'Enter' || event.shiftKey || event.altKey ||
              composing.current || event.nativeEvent.isComposing || event.nativeEvent.keyCode === 229
            ) return
            event.preventDefault()
            if (!event.repeat) submitDraft()
          }}
        />
        <AppButton
          variant="primary"
          shape="circle"
          size="large"
          icon={<ArrowUpOutlined />}
          aria-label="发送"
          aria-keyshortcuts="Enter Control+Enter Meta+Enter"
          title="发送（Enter / Ctrl+Enter / ⌘+Enter）"
          htmlType="submit"
          loading={pending}
          disabled={disabled}
        />
      </div>
      <p className={styles.composerShortcuts} id={`${id}-shortcuts`}>Enter 发送 · Shift + Enter 换行</p>
    </form>
  )
}
