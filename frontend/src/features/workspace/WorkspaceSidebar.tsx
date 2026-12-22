import { FileOutlined } from '@ant-design/icons'
import { Input, Select, Spin } from 'antd'

import { SidebarSection } from '../../components/navigation/SidebarSection'
import { useDatasetSession } from './DatasetSessionContext'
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
      <SidebarSection title="数据集">
        {datasets.length > 0 ? (
          <ul className={styles.datasetList} aria-label="已上传数据集">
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

        <p className={styles.sidebarNote}>
          {isDatasetListLoading
            ? '正在同步数据集列表…'
            : `共 ${datasets.length} 个已上传文件`}
        </p>
      </SidebarSection>

      <SidebarSection title="变量选择" status="planned">
        <Select
          className={styles.fullWidth}
          size="small"
          disabled
          placeholder="选择变量"
          aria-label="变量选择（计划中）"
        />
        <p className={styles.fieldHint}>待时序取数功能接入。</p>
      </SidebarSection>

      <SidebarSection title="时间范围" status="planned">
        <div className={styles.rangeRow}>
          <Input
            size="small"
            disabled
            placeholder="起始"
            aria-label="时间范围起始（计划中）"
          />
          <span className={styles.rangeSeparator}>–</span>
          <Input
            size="small"
            disabled
            placeholder="结束"
            aria-label="时间范围结束（计划中）"
          />
        </div>
        <p className={styles.fieldHint}>支持索引或真实时间坐标。</p>
      </SidebarSection>

      <SidebarSection title="空间范围" status="planned">
        <Select
          className={styles.fullWidth}
          size="small"
          disabled
          placeholder="点位 / 区域"
          aria-label="空间范围（计划中）"
        />
        <p className={styles.fieldHint}>待地图点选与区域选择接入。</p>
      </SidebarSection>
    </>
  )
}
