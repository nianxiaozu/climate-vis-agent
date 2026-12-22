import {
  DownloadOutlined,
  FileOutlined,
  UploadOutlined,
} from '@ant-design/icons'
import { Input, Select } from 'antd'

import { AppButton } from '../../components/common/AppButton'
import { SidebarSection } from '../../components/navigation/SidebarSection'
import { useDatasetSession } from './DatasetSessionContext'
import styles from './workspace.module.css'

export function WorkspaceSidebar() {
  const {
    phase,
    dataset,
    metadata,
    error,
    pendingFileName,
    isDownloading,
    openFilePicker,
    downloadDataset,
  } = useDatasetSession()

  const datasetState =
    phase === 'uploading'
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
        {dataset ? (
          <div className={styles.currentDataset} title={dataset.filename}>
            <span className={styles.datasetIcon} aria-hidden="true">
              <FileOutlined />
            </span>
            <span className={styles.datasetCopy}>
              <span className={styles.datasetFileName}>
                {dataset.filename}
              </span>
              <span className={styles.datasetState}>{datasetState}</span>
            </span>
          </div>
        ) : (
          <p className={styles.sidebarEmpty}>尚未上传数据集</p>
        )}

        <div className={styles.sidebarActions}>
          <AppButton
            block
            size="small"
            icon={<UploadOutlined />}
            onClick={openFilePicker}
          >
            上传数据集
          </AppButton>
          {dataset ? (
            <AppButton
              block
              variant="text"
              size="small"
              icon={<DownloadOutlined />}
              loading={isDownloading}
              onClick={() => void downloadDataset()}
            >
              下载原文件
            </AppButton>
          ) : null}
        </div>
        <p className={styles.sidebarNote}>
          当前会话仅保留最近上传的数据集。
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
