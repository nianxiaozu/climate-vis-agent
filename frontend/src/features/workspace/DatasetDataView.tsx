import {
  DatabaseOutlined,
  FileTextOutlined,
  FolderOpenOutlined,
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
    datasets,
    metadata,
    pendingFileName,
    isDeleting,
    openFilePicker,
    openDatasetPicker,
    refreshMetadata,
  } = useDatasetSession()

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
              onClick={openDatasetPicker}
            >
              更换文件
            </AppButton>
          </div>
        </div>
        <DatasetStructure key={dataset.dataset_id} metadata={metadata} datasetId={dataset.dataset_id} />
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

  const hasCatalog = datasets.length > 0
  return (
    <section className={styles.datasetWelcome} aria-labelledby="dataset-welcome-title">
      <span className={styles.datasetWelcomeIcon} aria-hidden="true"><DatabaseOutlined /></span>
      <h2 id="dataset-welcome-title">加载 NetCDF 数据集</h2>
      <p>打开已有数据集，或上传 .nc、.nc4、.cdf 文件，开始查看变量和绘制图表。</p>
      <div className={styles.datasetWelcomeActions}>
        {hasCatalog && <AppButton variant="primary" icon={<FolderOpenOutlined />} aria-haspopup="dialog"
          disabled={isDeleting} onClick={openDatasetPicker}>打开已有数据集</AppButton>}
        <AppButton variant={hasCatalog ? 'default' : 'primary'} icon={<UploadOutlined />}
          disabled={isDeleting} onClick={openFilePicker}>上传 NetCDF 文件</AppButton>
      </div>
    </section>
  )
}
