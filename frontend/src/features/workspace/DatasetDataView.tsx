import {
  DatabaseOutlined,
  DownloadOutlined,
  FileTextOutlined,
  ReloadOutlined,
  UploadOutlined,
} from '@ant-design/icons'
import { Spin, Typography } from 'antd'

import { AppButton } from '../../components/common/AppButton'
import { EmptyState } from '../../components/common/EmptyState'
import { useDatasetSession } from './DatasetSessionContext'
import { DatasetStructure } from './DatasetStructure'
import styles from './workspace.module.css'

export function DatasetDataView() {
  const {
    phase,
    dataset,
    metadata,
    pendingFileName,
    isDownloading,
    openFilePicker,
    refreshMetadata,
    downloadDataset,
  } = useDatasetSession()

  if (phase !== 'idle') {
    const title =
      phase === 'uploading'
        ? pendingFileName
          ? `正在上传 ${pendingFileName}`
          : '正在上传 NetCDF 文件'
        : '正在读取数据集结构'
    const description =
      phase === 'uploading'
        ? '上传完成后会自动读取数据集结构。'
        : '首次读取需要构建 DataNode 缓存，可能需要几秒。'
    return (
      <div className={styles.loadingState} role="status" aria-live="polite">
        <Spin size="small" />
        <div>
          <p className={styles.loadingTitle}>{title}</p>
          <p className={styles.loadingDescription}>{description}</p>
        </div>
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
              icon={<DownloadOutlined />}
              loading={isDownloading}
              onClick={() => void downloadDataset()}
            >
              下载原文件
            </AppButton>
            <AppButton
              variant="text"
              size="small"
              icon={<UploadOutlined />}
              onClick={openFilePicker}
            >
              更换文件
            </AppButton>
          </div>
        </div>
        <DatasetStructure metadata={metadata} />
      </div>
    )
  }

  if (dataset) {
    return (
      <EmptyState
        icon={<DatabaseOutlined />}
        title="尚未读取到数据集结构"
        description="原文件已保存。可以重新向后端请求结构；若文件内容无效，会继续返回解析错误。"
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

  return (
    <div className={styles.datasetEmptyWrap}>
      <EmptyState
        icon={<UploadOutlined />}
        title="加载 NetCDF 数据集"
        description="选择 NetCDF 文件后会自动上传并读取结构。成功后可在这里查看维度、变量、坐标和属性。支持 .nc / .nc4 / .cdf。"
        action={
          <AppButton
            variant="primary"
            icon={<UploadOutlined />}
            onClick={openFilePicker}
          >
            选择 NetCDF 文件
          </AppButton>
        }
      />
    </div>
  )
}
