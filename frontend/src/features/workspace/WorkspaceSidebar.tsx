import { FileOutlined } from '@ant-design/icons'
import { Spin } from 'antd'

import { SidebarSection } from '../../components/navigation/SidebarSection'
import { useDatasetSession } from './DatasetSessionContext'
import { DatasetAnalysisControls } from './DatasetAnalysisControls'
import { useWorkspaceAnalysis } from './WorkspaceAnalysisContext'
import styles from './workspace.module.css'

export function WorkspaceSidebar() {
  const {
    phase,
    dataset,
    datasets,
    metadata,
    error,
    pendingFileName,
    isDatasetListLoading,
    isDeleting,
    selectDataset,
  } = useDatasetSession()
  const analysis = useWorkspaceAnalysis()

  const datasetState =
    isDeleting
      ? '正在删除数据集…'
      : phase === 'uploading'
      ? pendingFileName
        ? `正在上传 ${pendingFileName}`
        : '正在上传文件…'
      : phase === 'reading'
        ? '正在读取结构…'
        : metadata
          ? '结构已读取'
          : error
            ? '结构读取失败'
            : '原文件已保存'

  return (
    <>
      <SidebarSection title="数据集目录" fill>
        {datasets.length > 0 ? (
          <ul
            className={styles.datasetList}
            aria-label="已上传数据集"
          >
            {datasets.map((item) => {
              const isSelected = dataset?.dataset_id === item.dataset_id
              return (
                <li key={item.dataset_id}>
                  <button
                    type="button"
                    className={`${styles.datasetListItem} ${
                      isSelected ? styles.datasetListItemSelected : ''
                    }`}
                    aria-pressed={isSelected}
                    disabled={phase !== 'idle' || isDeleting}
                    title={`${item.filename}\n${item.dataset_id}`}
                    onClick={() => void selectDataset(item)}
                  >
                    <span
                      className={styles.datasetListIcon}
                      aria-hidden="true"
                    >
                      <FileOutlined />
                    </span>
                    <span className={styles.datasetListCopy}>
                      <span
                        className={styles.datasetListName}
                        title={item.filename}
                      >
                        {item.filename}
                      </span>
                      <span className={styles.datasetListMeta}>
                        {isSelected
                          ? datasetState
                          : item.dataset_id.slice(0, 8)}
                      </span>
                    </span>
                  </button>
                </li>
              )
            })}
          </ul>
        ) : isDatasetListLoading ? (
          <div className={styles.datasetListStatus} role="status">
            <Spin size="small" />
            <span>正在读取数据集列表…</span>
          </div>
        ) : (
          <p className={styles.sidebarEmpty}>尚未上传数据集</p>
        )}
      </SidebarSection>

      <DatasetAnalysisControls analysis={analysis} metadata={metadata}
        disabled={phase !== 'idle' || isDeleting} docked />
    </>
  )
}
