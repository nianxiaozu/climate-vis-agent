import { FileOutlined } from '@ant-design/icons'
import { Spin } from 'antd'
import { useRef, useState, type KeyboardEvent, type PointerEvent } from 'react'

import { SidebarSection } from '../../components/navigation/SidebarSection'
import { useDatasetSession } from './DatasetSessionContext'
import { DatasetAnalysisControls } from './DatasetAnalysisControls'
import { useWorkspaceAnalysis } from './WorkspaceAnalysisContext'
import styles from './workspace.module.css'

const DEFAULT_LIST_HEIGHT = 218
const MIN_LIST_HEIGHT = 64
const MAX_LIST_HEIGHT = 420
const LIST_HEIGHT_STORAGE_KEY = 'workspace-dataset-list-height'

function clampListHeight(height: number) {
  return Math.min(MAX_LIST_HEIGHT, Math.max(MIN_LIST_HEIGHT, Math.round(height)))
}

function loadListHeight(): number | null {
  if (typeof window === 'undefined') return null
  const stored = window.localStorage.getItem(LIST_HEIGHT_STORAGE_KEY)
  const height = stored === null ? NaN : Number(stored)
  return Number.isFinite(height) ? clampListHeight(height) : null
}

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
  const [listHeight, setListHeight] = useState(loadListHeight)
  const listRef = useRef<HTMLUListElement>(null)
  const listDrag = useRef<{
    pointerId: number
    startY: number
    startHeight: number
    latestHeight?: number
  } | null>(null)

  function currentListHeight() {
    return listRef.current?.getBoundingClientRect().height || listHeight || DEFAULT_LIST_HEIGHT
  }

  function startListResize(event: PointerEvent<HTMLDivElement>) {
    if (event.button !== 0 || !event.isPrimary) return
    listDrag.current = {
      pointerId: event.pointerId,
      startY: event.clientY,
      startHeight: currentListHeight(),
    }
    event.currentTarget.setPointerCapture(event.pointerId)
  }

  function resizeList(event: PointerEvent<HTMLDivElement>) {
    const drag = listDrag.current
    if (!drag || drag.pointerId !== event.pointerId) return
    const height = clampListHeight(drag.startHeight + event.clientY - drag.startY)
    drag.latestHeight = height
    setListHeight(height)
  }

  function endListResize(event: PointerEvent<HTMLDivElement>) {
    const drag = listDrag.current
    if (!drag || drag.pointerId !== event.pointerId) return
    if (drag.latestHeight !== undefined) {
      window.localStorage.setItem(LIST_HEIGHT_STORAGE_KEY, String(drag.latestHeight))
    }
    listDrag.current = null
  }

  function resizeListWithKeyboard(event: KeyboardEvent<HTMLDivElement>) {
    let height = currentListHeight()
    switch (event.key) {
      case 'ArrowUp':
        height -= 16
        break
      case 'ArrowDown':
        height += 16
        break
      case 'Home':
        height = MIN_LIST_HEIGHT
        break
      case 'End':
        height = MAX_LIST_HEIGHT
        break
      default:
        return
    }
    event.preventDefault()
    const next = clampListHeight(height)
    setListHeight(next)
    window.localStorage.setItem(LIST_HEIGHT_STORAGE_KEY, String(next))
  }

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
          <ul
            ref={listRef}
            id="workspace-dataset-list"
            className={styles.datasetList}
            aria-label="已上传数据集"
            style={{
              height: listHeight ?? undefined,
              minHeight: MIN_LIST_HEIGHT,
              maxHeight: listHeight ?? DEFAULT_LIST_HEIGHT,
            }}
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

      {datasets.length > 0 && (
        <div
          className={styles.datasetListResize}
          role="separator"
          tabIndex={0}
          aria-orientation="horizontal"
          aria-label="调整数据集列表高度"
          aria-controls="workspace-dataset-list"
          aria-valuemin={MIN_LIST_HEIGHT}
          aria-valuemax={MAX_LIST_HEIGHT}
          aria-valuenow={listHeight ?? DEFAULT_LIST_HEIGHT}
          onPointerDown={startListResize}
          onPointerMove={resizeList}
          onPointerUp={endListResize}
          onPointerCancel={endListResize}
          onLostPointerCapture={endListResize}
          onKeyDown={resizeListWithKeyboard}
        />
      )}

      <DatasetAnalysisControls analysis={analysis} metadata={metadata} disabled={phase !== 'idle' || isDeleting} />
    </>
  )
}
