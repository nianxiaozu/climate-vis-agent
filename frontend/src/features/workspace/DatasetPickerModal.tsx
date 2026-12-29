import { FileOutlined, SearchOutlined } from '@ant-design/icons'
import { Empty, Input, Modal, Spin } from 'antd'
import { useEffect, useMemo, useState } from 'react'

import type { DatasetItem } from '../../api/types'
import styles from './workspace.module.css'

interface DatasetPickerModalProps {
  open: boolean
  datasets: DatasetItem[]
  currentDatasetId: string | null
  includedDatasetIds?: ReadonlySet<string>
  loading: boolean
  onSelect: (item: DatasetItem) => void
  onClose: () => void
}

export function DatasetPickerModal({
  open,
  datasets,
  currentDatasetId,
  includedDatasetIds,
  loading,
  onSelect,
  onClose,
}: DatasetPickerModalProps) {
  const [query, setQuery] = useState('')

  useEffect(() => {
    if (open) {
      setQuery('')
    }
  }, [open])

  const normalizedQuery = query.trim().toLowerCase()
  const filteredDatasets = useMemo(
    () =>
      normalizedQuery
        ? datasets.filter(
            (item) =>
              item.filename.toLowerCase().includes(normalizedQuery) ||
              item.dataset_id.toLowerCase().includes(normalizedQuery),
          )
        : datasets,
    [datasets, normalizedQuery],
  )

  return (
    <Modal
      open={open}
      title={includedDatasetIds ? '添加数据集到 Agent' : '选择已有数据集'}
      footer={null}
      width={620}
      onCancel={onClose}
    >
      <div className={styles.pickerSearchRow}>
        <Input
          allowClear
          autoFocus
          prefix={<SearchOutlined aria-hidden="true" />}
          placeholder="按文件名或数据集 ID 搜索"
          aria-label="搜索已有数据集"
          value={query}
          onChange={(event) => setQuery(event.target.value)}
        />
        <span className={styles.pickerCount}>
          {loading
            ? '同步中…'
            : `${filteredDatasets.length} / ${datasets.length} 个数据集`}
        </span>
      </div>

      {loading ? (
        <div className={styles.pickerStatus} role="status">
          <Spin size="small" />
          <span>正在读取数据集列表…</span>
        </div>
      ) : datasets.length === 0 ? (
        <div className={styles.pickerEmpty}>
          <Empty
            image={Empty.PRESENTED_IMAGE_SIMPLE}
            description="尚无已上传数据集，请先通过工具栏“文件 → 上传数据集”添加。"
          />
        </div>
      ) : filteredDatasets.length === 0 ? (
        <div className={styles.pickerEmpty}>
          <Empty
            image={Empty.PRESENTED_IMAGE_SIMPLE}
            description="没有匹配的数据集，请调整搜索关键词。"
          />
        </div>
      ) : (
        <ul className={styles.pickerList} aria-label="已有数据集列表">
          {filteredDatasets.map((item) => {
            const isCurrent = item.dataset_id === currentDatasetId
            const action = isCurrent ? '当前' : includedDatasetIds?.has(item.dataset_id) ? '已加入' : includedDatasetIds ? '加入' : '选择'
            return (
              <li key={item.dataset_id}>
                <button
                  type="button"
                  className={`${styles.pickerItem} ${
                    isCurrent ? styles.pickerItemCurrent : ''
                  }`}
                  aria-pressed={isCurrent}
                  onClick={() => onSelect(item)}
                >
                  <span className={styles.pickerItemIcon} aria-hidden="true">
                    <FileOutlined />
                  </span>
                  <span className={styles.pickerItemCopy}>
                    <span className={styles.pickerItemName}>
                      {item.filename}
                    </span>
                    <span className={styles.pickerItemId}>
                      {item.dataset_id}
                    </span>
                  </span>
                  <span className={styles.pickerItemAction}>
                    {action}
                  </span>
                </button>
              </li>
            )
          })}
        </ul>
      )}
    </Modal>
  )
}
