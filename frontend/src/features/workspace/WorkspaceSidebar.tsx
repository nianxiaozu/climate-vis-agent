import { FileOutlined } from '@ant-design/icons'
import { Input, Select, Spin } from 'antd'
import { useRef, useState, type KeyboardEvent, type PointerEvent } from 'react'

import { AppButton } from '../../components/common/AppButton'
import { SidebarSection } from '../../components/navigation/SidebarSection'
import { useDatasetSession } from './DatasetSessionContext'
import { ROLE_KEYS, ROLE_LABELS } from './dimensionMapping'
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
  const {
    selectedVariableName,
    selectedVariable,
    roleMapping,
    inference,
    mappingErrors,
    mappingLoading,
    mappingReadError,
    mappingSaveError,
    mappingSaved,
    mappingSaving,
    canSaveMapping,
    retryMapping,
    saveMapping,
    ranges,
    selectVariable,
    setRoleDimension,
    updateRange,
  } = useWorkspaceAnalysis()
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

  const controlsDisabled =
    !selectedVariable || phase !== 'idle' || isDeleting || mappingLoading
  const timeDisabled = controlsDisabled || !roleMapping.time
  const latDisabled = controlsDisabled || !roleMapping.lat
  const lonDisabled = controlsDisabled || !roleMapping.lon
  const variableOptions =
    metadata?.variables.map((variable) => ({
      label: variable.name,
      value: variable.name,
    })) ?? []
  const dimensionOptions = selectedVariable
    ? selectedVariable.dimensions.map((dimension) => ({
        label: dimension,
        value: dimension,
      }))
    : []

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

      <SidebarSection title="变量选择">
        <Select
          className={styles.fullWidth}
          size="small"
          aria-label="变量选择"
          placeholder={
            metadata
              ? metadata.variables.length > 0
                ? '选择数据变量'
                : '没有数据变量'
              : '请先选择数据集'
          }
          value={selectedVariableName ?? undefined}
          options={variableOptions}
          disabled={
            !metadata ||
            metadata.variables.length === 0 ||
            phase !== 'idle' ||
            isDeleting
          }
          onChange={(value) => selectVariable(value)}
        />
      </SidebarSection>

      <SidebarSection title="时间范围">
        <div className={styles.rangeRow}>
          <Input
            size="small"
            placeholder="起始"
            aria-label="时间范围起始"
            value={ranges.timeStart}
            disabled={timeDisabled}
            onChange={(event) => updateRange('timeStart', event.target.value)}
          />
          <span className={styles.rangeSeparator}>–</span>
          <Input
            size="small"
            placeholder="结束"
            aria-label="时间范围结束"
            value={ranges.timeEnd}
            disabled={timeDisabled}
            onChange={(event) => updateRange('timeEnd', event.target.value)}
          />
        </div>
      </SidebarSection>

      <SidebarSection title="空间范围">
        <div className={styles.rangeFieldRow}>
          <span className={styles.rangeFieldLabel}>lat</span>
          <Input
            size="small"
            placeholder="最小"
            aria-label="纬度范围最小值"
            value={ranges.latMin}
            disabled={latDisabled}
            onChange={(event) => updateRange('latMin', event.target.value)}
          />
          <span className={styles.rangeSeparator}>–</span>
          <Input
            size="small"
            placeholder="最大"
            aria-label="纬度范围最大值"
            value={ranges.latMax}
            disabled={latDisabled}
            onChange={(event) => updateRange('latMax', event.target.value)}
          />
        </div>
        <div className={styles.rangeFieldRow}>
          <span className={styles.rangeFieldLabel}>lon</span>
          <Input
            size="small"
            placeholder="最小"
            aria-label="经度范围最小值"
            value={ranges.lonMin}
            disabled={lonDisabled}
            onChange={(event) => updateRange('lonMin', event.target.value)}
          />
          <span className={styles.rangeSeparator}>–</span>
          <Input
            size="small"
            placeholder="最大"
            aria-label="经度范围最大值"
            value={ranges.lonMax}
            disabled={lonDisabled}
            onChange={(event) => updateRange('lonMax', event.target.value)}
          />
        </div>
      </SidebarSection>

      <SidebarSection title="维度角色映射">
        {ROLE_KEYS.map((role) => (
          <div className={styles.roleMappingRow} key={role}>
            <label
              className={styles.roleMappingLabel}
              htmlFor={`role-mapping-${role}`}
            >
              {ROLE_LABELS[role]}
            </label>
            <Select
              id={`role-mapping-${role}`}
              className={styles.roleMappingSelect}
              size="small"
              aria-label={`${role} 角色维度`}
              value={roleMapping[role] ?? ''}
              disabled={controlsDisabled || mappingSaving}
              options={[
                { value: '', label: '未映射' },
                ...dimensionOptions,
              ]}
              onChange={(value) =>
                setRoleDimension(role, value === '' ? null : value)
              }
            />
          </div>
        ))}
        {!mappingSaved && inference?.hints.map((hint) => (
          <p className={styles.mappingHint} key={hint}>
            {hint}
          </p>
        ))}
        {mappingErrors.length > 0 ? (
          <p className={styles.mappingError} role="alert">
            {mappingErrors.join(' ')}
          </p>
        ) : null}
        {selectedVariable && (
          <div className={styles.mappingActions}>
            <AppButton size="small" disabled={!canSaveMapping || controlsDisabled}
              loading={mappingSaving} onClick={() => void saveMapping()}>保存映射</AppButton>
            {mappingLoading && <span role="status">正在读取映射…</span>}
            {mappingSaved && !mappingLoading && <span role="status">已保存</span>}
            {mappingReadError && <AppButton size="small" variant="text" onClick={retryMapping}>重试读取</AppButton>}
          </div>
        )}
        {mappingReadError && <p className={styles.mappingError} role="alert">{mappingReadError}</p>}
        {mappingSaveError && <p className={styles.mappingError} role="alert">{mappingSaveError}</p>}
      </SidebarSection>
    </>
  )
}
