import { FileOutlined } from '@ant-design/icons'
import { Input, Select, Spin } from 'antd'

import { SidebarSection } from '../../components/navigation/SidebarSection'
import { useDatasetSession } from './DatasetSessionContext'
import { ROLE_KEYS, ROLE_LABELS } from './dimensionMapping'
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
  const {
    selectedVariableName,
    selectedVariable,
    roleMapping,
    inference,
    mappingErrors,
    ranges,
    selectVariable,
    setRoleDimension,
    updateRange,
  } = useWorkspaceAnalysis()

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
    !selectedVariable || phase !== 'idle' || isDeleting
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
        <p className={styles.fieldHint}>
          {selectedVariable
            ? `变量维度：${
                selectedVariable.dimensions.length > 0
                  ? selectedVariable.dimensions.join('、')
                  : '标量'
              }`
            : '从当前数据集的数据变量中选择一个变量。'}
        </p>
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
        <p className={styles.fieldHint}>
          {!selectedVariable
            ? '选择变量后可用。'
            : roleMapping.time
              ? '数值或 ISO 时间字符串，闭区间。'
              : '请先在“维度角色映射”中指定 time 维度。'}
        </p>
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
        <p className={styles.fieldHint}>
          {!selectedVariable
            ? '选择变量后，按映射的 lat / lon 坐标闭区间筛选。'
            : '按映射后的纬度/经度坐标做数值闭区间筛选。'}
        </p>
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
              disabled={!selectedVariable || phase !== 'idle' || isDeleting}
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
        {inference?.hints.map((hint) => (
          <p className={styles.mappingHint} key={hint}>
            {hint}
          </p>
        ))}
        {mappingErrors.length > 0 ? (
          <p className={styles.mappingError} role="alert">
            {mappingErrors.join(' ')}
          </p>
        ) : null}
        <p className={styles.fieldHint}>
          基于当前变量的维度自动推断，可手动调整；同一角色命中多个维度时不会静默猜测。
        </p>
      </SidebarSection>
    </>
  )
}
