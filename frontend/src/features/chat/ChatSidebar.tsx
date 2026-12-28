import {
  ArrowLeftOutlined,
  FileOutlined,
  PlusOutlined,
} from '@ant-design/icons'
import { useNavigate } from 'react-router-dom'

import { AppButton } from '../../components/common/AppButton'
import { SidebarSection } from '../../components/navigation/SidebarSection'
import { useDatasetSession } from '../workspace/DatasetSessionContext'
import { useWorkspaceAnalysis } from '../workspace/WorkspaceAnalysisContext'
import { useChatSession } from './ChatSessionContext'
import styles from './chat.module.css'

export function ChatSidebar() {
  const navigate = useNavigate()
  const { dataset } = useDatasetSession()
  const { selectedVariable } = useWorkspaceAnalysis()
  const { turns, draft, reset } = useChatSession()

  return (
    <>
      <SidebarSection title="会话">
        <AppButton
          block
          size="small"
          icon={<PlusOutlined />}
          disabled={!turns.length && !draft}
          title="清空当前对话，开始新对话"
          onClick={reset}
        >
          新对话
        </AppButton>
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
              {selectedVariable && <span className={styles.contextFileId}>{selectedVariable.name}</span>}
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
