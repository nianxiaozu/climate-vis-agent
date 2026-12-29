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
  const {
    conversations, conversationId, listing, creating, listError,
    newConversation, selectConversation, refreshConversations,
  } = useChatSession()

  return (
    <>
      <SidebarSection title="会话">
        <AppButton
          block
          size="small"
          icon={<PlusOutlined />}
          loading={creating}
          onClick={newConversation}
        >
          新对话
        </AppButton>
        {listError && (
          <div className={styles.sessionStatus}>
            <p role="alert">{listError}</p>
            <AppButton size="small" variant="text" onClick={refreshConversations}>重试列表</AppButton>
          </div>
        )}
        {listing && !conversations.length && <p className={styles.sessionStatus} role="status">正在读取会话…</p>}
        {conversations.length > 0 && (
          <ul className={styles.conversationList} aria-label="历史会话">
            {conversations.map(({ id, title }) => (
              <li key={id}>
                <button type="button" className={styles.conversationItem} title={title}
                  aria-current={id === conversationId ? 'true' : undefined}
                  disabled={creating} onClick={() => selectConversation(id)}>
                  {title}
                </button>
              </li>
            ))}
          </ul>
        )}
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
