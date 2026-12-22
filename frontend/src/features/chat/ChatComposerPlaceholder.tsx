import { SendOutlined } from '@ant-design/icons'
import { Input } from 'antd'

import { AppButton } from '../../components/common/AppButton'
import { FeatureStatusTag } from '../../components/common/FeatureStatusTag'
import styles from './chat.module.css'

export function ChatComposerPlaceholder() {
  return (
    <div className={styles.composerArea}>
      <div className={styles.composerBox}>
        <Input.TextArea
          className={styles.composerInput}
          disabled
          autoSize={{ minRows: 2, maxRows: 4 }}
          placeholder="Agent 工作流接入后，可在此输入分析问题…"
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
      <div className={styles.composerHint}>
        <FeatureStatusTag status="planned" />
        <span>Agent 工作流尚未接入，输入区暂不可用。</span>
      </div>
    </div>
  )
}
