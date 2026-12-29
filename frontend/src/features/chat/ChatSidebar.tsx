import {
  ArrowLeftOutlined,
  CloseOutlined,
  DownOutlined,
  DeleteOutlined,
  FileOutlined,
  PlusOutlined,
} from '@ant-design/icons'
import { Modal, Spin } from 'antd'
import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'

import { ApiError } from '../../api/client'
import type { AgentConversation, DatasetItem } from '../../api/types'
import { AppButton } from '../../components/common/AppButton'
import { SidebarSection } from '../../components/navigation/SidebarSection'
import { DatasetAnalysisControls } from '../workspace/DatasetAnalysisControls'
import { useDatasetSession } from '../workspace/DatasetSessionContext'
import { useChatData } from './ChatDataContext'
import { useChatSession } from './ChatSessionContext'
import styles from './chat.module.css'

function ChatDatasetSettings({ dataset }: { dataset: DatasetItem }) {
  const { activeId, controls, activateDataset, removeDataset } = useChatData()
  const id = dataset.dataset_id
  const active = activeId === id
  const [expanded, setExpanded] = useState(active)
  const current = controls[id]
  const variable = current?.analysis.selectedVariableName

  useEffect(() => {
    if (active) setExpanded(true)
  }, [active])

  return (
    <details className={styles.contextCard} open={expanded}
      onToggle={(event) => setExpanded(event.currentTarget.open)}>
      <summary className={styles.contextSummary}>
        <span className={styles.contextIcon} aria-hidden="true"><FileOutlined /></span>
        <span className={styles.contextCopy}>
          <span className={styles.contextFileName} title={dataset.filename}>{dataset.filename}</span>
          {variable && <span className={styles.contextFileId} title={variable}>{variable}</span>}
        </span>
        {active && <span className={styles.contextCurrent}>当前</span>}
        <DownOutlined className={styles.contextChevron} aria-hidden="true" />
      </summary>
      <div className={styles.contextSettings}>
        <div className={styles.contextActions}>
          <code className={styles.contextFileId} title={id}>{id}</code>
          {!active && <AppButton size="small" onClick={() => activateDataset(id)}>设为当前</AppButton>}
          <AppButton size="small" variant="text" icon={<CloseOutlined />}
            aria-label={`移出上下文 ${dataset.filename}`} title="移出上下文" onClick={() => removeDataset(id)} />
        </div>
        {!current || current.loading ? (
          <div className={styles.contextStatus} role="status"><Spin size="small" /> 正在读取结构…</div>
        ) : current.error ? (
          <div className={styles.contextStatus}>
            <p className={styles.toolError} role="alert">{current.error}</p>
            <AppButton size="small" onClick={current.retry}>重试读取</AppButton>
          </div>
        ) : (
          <DatasetAnalysisControls analysis={current.analysis} metadata={current.metadata} disabled={false} />
        )}
      </div>
    </details>
  )
}

export function ChatSidebar() {
  const navigate = useNavigate()
  const { openDatasetPicker, phase, isDeleting } = useDatasetSession()
  const { entries } = useChatData()
  const {
    conversations, conversationId, listing, listError,
    newConversation, selectConversation, refreshConversations, deleteConversation,
  } = useChatSession()
  const [deleteTarget, setDeleteTarget] = useState<AgentConversation | null>(null)
  const [deleting, setDeleting] = useState(false)
  const [deleteError, setDeleteError] = useState<string | null>(null)

  async function confirmDelete() {
    if (!deleteTarget || deleting) return
    setDeleting(true)
    setDeleteError(null)
    try {
      await deleteConversation(deleteTarget.id)
      setDeleteTarget(null)
    } catch (error) {
      setDeleteError(error instanceof ApiError ? error.message : '删除会话失败，请重试。')
    } finally {
      setDeleting(false)
    }
  }

  return (
    <>
      <SidebarSection title="会话">
        <AppButton
          block
          size="small"
          icon={<PlusOutlined />}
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
            {conversations.map((item) => (
              <li key={item.id} className={styles.conversationRow}>
                <button type="button" className={styles.conversationItem} title={item.title}
                  aria-current={item.id === conversationId ? 'true' : undefined}
                  onClick={() => selectConversation(item.id)}>
                  {item.title}
                </button>
                <AppButton variant="text" size="small" className={styles.deleteConversation}
                  icon={<DeleteOutlined />} title="删除会话" aria-label={`删除会话 ${item.title}`}
                  onClick={() => {
                    setDeleteError(null)
                    setDeleteTarget(item)
                  }} />
              </li>
            ))}
          </ul>
        )}
      </SidebarSection>

      <SidebarSection title="当前数据上下文">
        <AppButton block size="small" icon={<PlusOutlined />} onClick={openDatasetPicker}
          disabled={phase !== 'idle' || isDeleting}>添加数据集</AppButton>
        {entries.map(({ dataset }) => <ChatDatasetSettings key={dataset.dataset_id} dataset={dataset} />)}
        {entries.length === 0 && <p className={styles.sidebarHint}>尚未选择数据集</p>}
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
      <Modal open={deleteTarget !== null} title="删除会话" okText="确认删除" cancelText="取消"
        confirmLoading={deleting} okButtonProps={{ danger: true, disabled: deleting }}
        cancelButtonProps={{ disabled: deleting }} closable={!deleting} keyboard={!deleting}
        mask={{ closable: !deleting }} onOk={() => { void confirmDelete() }}
        onCancel={() => { if (!deleting) setDeleteTarget(null) }}>
        <p className={styles.deleteMessage}>确定删除「{deleteTarget?.title}」及其全部消息和工具结果吗？此操作不可恢复。</p>
        {deleteError && <p className={styles.toolError} role="alert">{deleteError}</p>}
      </Modal>
    </>
  )
}
