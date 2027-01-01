import { Input, Select } from 'antd'
import { useId } from 'react'

import type { DatasetMetadata } from '../../api/types'
import { AppButton } from '../../components/common/AppButton'
import { SidebarSection } from '../../components/navigation/SidebarSection'
import { ROLE_KEYS, ROLE_LABELS } from './dimensionMapping'
import type { DatasetAnalysisValue } from './WorkspaceAnalysisContext'
import styles from './workspace.module.css'

export function DatasetAnalysisControls({ analysis, metadata, disabled, docked = false }: {
  analysis: DatasetAnalysisValue
  metadata: DatasetMetadata | null
  disabled: boolean
  docked?: boolean
}) {
  const id = useId()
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
  } = analysis
  const controlsDisabled =
    !selectedVariable || disabled || mappingLoading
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

  const controls = (
    <>
      <SidebarSection title="变量选择" inline>
        <Select
          id={`${id}-variable`}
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
          disabled={variableOptions.length === 0 || disabled}
          onChange={(value) => selectVariable(value)}
        />
      </SidebarSection>

      <SidebarSection title="时间范围" inline>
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
              htmlFor={`${id}-role-mapping-${role}`}
            >
              {ROLE_LABELS[role]}
            </label>
            <Select
              id={`${id}-role-mapping-${role}`}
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

  if (docked) {
    return (
      <SidebarSection title="当前数据集" docked defaultHeightRatio={0.56} heightStorageKey="workspace-sidebar-panel-height-ratio">
        {controls}
      </SidebarSection>
    )
  }

  return controls
}
