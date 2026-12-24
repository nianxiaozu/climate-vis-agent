import {
  DatabaseOutlined,
  FileTextOutlined,
  FolderOpenOutlined,
  ReloadOutlined,
} from '@ant-design/icons'
import { Spin, Typography } from 'antd'
import { useState } from 'react'

import { AppButton } from '../../components/common/AppButton'
import { EmptyState } from '../../components/common/EmptyState'
import { useDatasetSession } from './DatasetSessionContext'
import { DatasetPickerModal } from './DatasetPickerModal'
import { DatasetStructure } from './DatasetStructure'
import styles from './workspace.module.css'

export function DatasetDataView() {
  const {
    phase,
    dataset,
    datasets,
    metadata,
    pendingFileName,
    isDatasetListLoading,
    selectDataset,
    refreshMetadata,
  } = useDatasetSession()
  const [isPickerOpen, setIsPickerOpen] = useState(false)

  if (phase !== 'idle') {
    const title =
      phase === 'uploading'
        ? pendingFileName
          ? `正在上传 ${pendingFileName}`
          : '正在上传 NetCDF 文件'
        : '正在读取数据集结构'
    return (
      <div className={styles.loadingState} role="status" aria-live="polite">
        <Spin size="small" />
        <p className={styles.loadingTitle}>{title}</p>
      </div>
    )
  }

  if (metadata && dataset) {
    return (
      <div className={styles.datasetView}>
        <div className={styles.datasetHeader}>
          <div className={styles.datasetTitleBlock}>
            <FileTextOutlined
              className={styles.datasetTitleIcon}
              aria-hidden="true"
            />
            <div className={styles.datasetTitleCopy}>
              <h2 className={styles.datasetTitle}>{metadata.filename}</h2>
              <div className={styles.datasetIdentity}>
                <span>数据集 ID</span>
                <Typography.Text
                  className={styles.datasetId}
                  copyable={{ text: dataset.dataset_id }}
                >
                  {dataset.dataset_id}
                </Typography.Text>
              </div>
            </div>
          </div>
          <div className={styles.datasetActions}>
            <AppButton
              size="small"
              icon={<ReloadOutlined />}
              onClick={() => void refreshMetadata()}
            >
              刷新结构
            </AppButton>
            <AppButton
              size="small"
              icon={<FolderOpenOutlined />}
              aria-haspopup="dialog"
              onClick={() => setIsPickerOpen(true)}
            >
              更换文件
            </AppButton>
          </div>
        </div>
        <DatasetStructure key={dataset.dataset_id} metadata={metadata} datasetId={dataset.dataset_id} />
        <DatasetPickerModal
          open={isPickerOpen}
          datasets={datasets}
          currentDatasetId={dataset.dataset_id}
          loading={isDatasetListLoading}
          onClose={() => setIsPickerOpen(false)}
          onSelect={(item) => {
            setIsPickerOpen(false)
            void selectDataset(item)
          }}
        />
      </div>
    )
  }

  if (dataset) {
    return (
      <EmptyState
        icon={<DatabaseOutlined />}
        title="尚未读取到数据集结构"
        action={
          <AppButton
            icon={<ReloadOutlined />}
            onClick={() => void refreshMetadata()}
          >
            重试读取结构
          </AppButton>
        }
      />
    )
  }

  if (datasets.length > 0) {
    return (
      <div className={styles.datasetEmptyWrap}>
        <EmptyState
          icon={<DatabaseOutlined />}
          title="从侧边栏选择数据集"
          description={`已加载 ${datasets.length} 个已上传数据集`}
        />
      </div>
    )
  }

  return (
    <div className={styles.datasetEmptyWrap}>
      <EmptyState
        icon={<DatabaseOutlined />}
        title="加载 NetCDF 数据集"
        description="文件 → 上传数据集（.nc / .nc4 / .cdf）"
      />
    </div>
  )
}
