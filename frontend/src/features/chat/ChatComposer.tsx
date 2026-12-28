import { SendOutlined } from '@ant-design/icons'
import { Input } from 'antd'

import { AppButton } from '../../components/common/AppButton'
import { MAX_MESSAGE_LENGTH, useChatSession } from './ChatSessionContext'
import styles from './chat.module.css'

export function ChatComposer({ onSend, blockedReason }: { onSend: () => void; blockedReason: string | null }) {
  const { draft, setDraft, pending } = useChatSession()
  const disabled = pending || Boolean(blockedReason) || !draft.trim()

  return (
    <form className={styles.composerArea} onSubmit={(event) => {
      event.preventDefault()
      if (!disabled) onSend()
    }}>
      {blockedReason && <p className={styles.composerHint} id="chat-composer-hint">{blockedReason}</p>}
      <div className={styles.composerBox}>
        <Input.TextArea
          className={styles.composerInput}
          autoSize={{ minRows: 2, maxRows: 4 }}
          placeholder="输入消息…"
          aria-label="消息输入"
          aria-describedby={blockedReason ? 'chat-composer-hint' : undefined}
          maxLength={MAX_MESSAGE_LENGTH}
          value={draft}
          onChange={(event) => setDraft(event.target.value)}
        />
        <AppButton
          variant="primary"
          icon={<SendOutlined />}
          aria-label="发送"
          htmlType="submit"
          loading={pending}
          disabled={disabled}
        >
          发送
        </AppButton>
      </div>
    </form>
  )
}
