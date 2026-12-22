import {
  ArrowLeftOutlined,
  FileOutlined,
  PlusOutlined,
} from '@ant-design/icons'
import { useNavigate } from 'react-router-dom'

import { AppButton } from '../../components/common/AppButton'
import { SidebarSection } from '../../components/navigation/SidebarSection'
import { useDatasetSession } from '../workspace/DatasetSessionContext'
import styles from './chat.module.css'

export function ChatSidebar() {
  const navigate = useNavigate()
  const { dataset } = useDatasetSession()

  return (
    <>
      <SidebarSection title="会话" status="planned">
        <AppButton
          block
          size="small"
          icon={<PlusOutlined />}
          disabled
          title="Agent 工作流尚未接入"
        >
          新对话
        </AppButton>
        <p className={styles.sidebarHint}>
          暂无会话。Agent 工作流接入后，会话列表会显示在这里。
        </p>
      </SidebarSection>

      <SidebarSection title="当前数据上下文">
        {dataset ? (
          <div className={styles.contextCard} title={dataset.filename}>
            <span className={styles.contextIcon} aria-hidden="true">
              <FileOutlined />
            </span>
            <span className={styles.contextCopy}>
              <span className={styles.contextFileName}>
                {dataset.filename}
              </span>
              <span className={styles.contextFileId} title={dataset.dataset_id}>
                {dataset.dataset_id}
              </span>
            </span>
          </div>
        ) : (
          <p className={styles.sidebarHint}>尚未选择数据集</p>
        )}
      </SidebarSection>

      <div className={styles.sidebarBackArea}>
        <AppButton
          block
          variant="text"
          size="small"
          icon={<ArrowLeftOutlined />}
          onClick={() => navigate('/workspace')}
        >
          返回工作台
        </AppButton>
      </div>
    </>
  )
}
