import { SendOutlined } from '@ant-design/icons'
import { Input } from 'antd'

import { AppButton } from '../../components/common/AppButton'
import styles from './chat.module.css'

export function ChatComposerPlaceholder() {
  return (
    <div className={styles.composerArea}>
      <div className={styles.composerBox}>
        <Input.TextArea
          className={styles.composerInput}
          disabled
          autoSize={{ minRows: 2, maxRows: 4 }}
          placeholder="输入消息…"
          aria-label="消息输入（尚未接入）"
        />
        <AppButton
          variant="primary"
          icon={<SendOutlined />}
          disabled
          title="Agent 工作流尚未接入"
        >
          发送
        </AppButton>
      </div>
    </div>
  )
}
