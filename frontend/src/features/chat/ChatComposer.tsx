import { SendOutlined } from '@ant-design/icons'
import { Input } from 'antd'
import { useId, useRef } from 'react'

import { AppButton } from '../../components/common/AppButton'
import { MAX_MESSAGE_LENGTH, useChatSession } from './ChatSessionContext'
import styles from './chat.module.css'

export function ChatComposer({ onSend, blockedReason }: { onSend: () => void; blockedReason: string | null }) {
  const { draft, setDraft, pending } = useChatSession()
  const disabled = pending || Boolean(blockedReason) || !draft.trim()
  const id = useId()
  const composing = useRef(false)

  function submitDraft() {
    if (!disabled) onSend()
  }

  return (
    <form className={styles.composerArea} onSubmit={(event) => {
      event.preventDefault()
      submitDraft()
    }}>
      {blockedReason && <p className={styles.composerHint} id={`${id}-blocked`}>{blockedReason}</p>}
      <div className={styles.composerBox}>
        <Input.TextArea
          className={styles.composerInput}
          autoSize={{ minRows: 2, maxRows: 6 }}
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
        <div className={styles.composerActions}>
          <p className={styles.composerShortcuts} id={`${id}-shortcuts`}>
            <span><kbd>Enter</kbd> 发送</span>
            <span><kbd>Shift</kbd> + <kbd>Enter</kbd> 换行</span>
          </p>
          <AppButton
            variant="primary"
            icon={<SendOutlined />}
            aria-label="发送"
            aria-keyshortcuts="Enter Control+Enter Meta+Enter"
            title="发送（Enter / Ctrl+Enter / ⌘+Enter）"
            htmlType="submit"
            loading={pending}
            disabled={disabled}
          >
            发送
          </AppButton>
        </div>
      </div>
    </form>
  )
}
