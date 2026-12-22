import { FileOutlined } from '@ant-design/icons'
import { Modal } from 'antd'

import type { DatasetItem } from '../../api/types'
import styles from './workspace.module.css'

interface DeleteDatasetModalProps {
  dataset: DatasetItem | null
  deleting: boolean
  onConfirm: () => void | Promise<void>
  onCancel: () => void
}

export function DeleteDatasetModal({
  dataset,
  deleting,
  onConfirm,
  onCancel,
}: DeleteDatasetModalProps) {
  return (
    <Modal
      open={dataset !== null}
      title="删除数据集"
      okText="确认删除"
      cancelText="取消"
      width={480}
      confirmLoading={deleting}
      okButtonProps={{ danger: true, disabled: deleting }}
      cancelButtonProps={{ disabled: deleting }}
      closable={!deleting}
      mask={{ closable: !deleting }}
      keyboard={!deleting}
      onOk={() => {
        void onConfirm()
      }}
      onCancel={onCancel}
    >
      {dataset ? (
        <>
          <p className={styles.deleteLead}>确定删除以下数据集吗？</p>
          <div className={styles.deleteTarget}>
            <span className={styles.deleteTargetIcon} aria-hidden="true">
              <FileOutlined />
            </span>
            <span className={styles.deleteTargetCopy}>
              <span className={styles.deleteTargetName}>
                {dataset.filename}
              </span>
              <span className={styles.deleteTargetId}>
                {dataset.dataset_id}
              </span>
            </span>
          </div>
          <p className={styles.deleteWarning}>
            将同时删除 data/update 中的原始 NetCDF 文件与 data/output
            中的 DataNode 缓存。此操作不可恢复。
          </p>
        </>
      ) : null}
    </Modal>
  )
}
