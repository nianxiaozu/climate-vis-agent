import { useEffect, useMemo, useState } from 'react'
import { Select } from 'antd'

import { getVariableData } from '../../api/client'
import { EChartBox } from '../../components/charts/EChartBox'
import { AppButton } from '../../components/common/AppButton'
import { EmptyState } from '../../components/common/EmptyState'
import { buildSelectionRequest } from './analysisSelection'
import {
  buildLineOption,
  buildMatrixFieldOption,
  buildSpatialFieldOption,
  countFiniteMatrixValues,
  formatNumberValue,
} from './chartOptions'
import { useDatasetSession } from './DatasetSessionContext'
import { useAbortableQuery } from './useAbortableQuery'
import {
  asNumericMatrix,
  asNumericVector,
  getRoleForDimension,
  getVariableCoordinate,
  getVariableDataDims,
  transposeMatrix,
} from './variableData'
import { useWorkspaceAnalysis } from './WorkspaceAnalysisContext'
import {
  RequestError,
  RequestLoading,
  ResultHeader,
} from './WorkspaceRequestFeedback'
import styles from './workspace.module.css'

export function WorkspaceAnalysisView({
  active = true,
}: {
  active?: boolean
}) {
  const { dataset } = useDatasetSession()
  const { selectedVariable, roleMapping, ranges, branch } =
    useWorkspaceAnalysis()
  const [reduceDims, setReduceDims] = useState<string[]>([])
  const [submittedDims, setSubmittedDims] = useState<string[] | null>(null)

  const dimensionKey = selectedVariable
    ? `${selectedVariable.name}:${selectedVariable.dimensions.join('|')}`
    : ''

  useEffect(() => {
    setReduceDims([])
    setSubmittedDims(null)
  }, [dimensionKey])

  const built = useMemo(
    () =>
      buildSelectionRequest({
        variable: selectedVariable?.name ?? null,
        dimensions: selectedVariable?.dimensions ?? [],
        mapping: roleMapping,
        ranges,
      }),
    [selectedVariable, roleMapping, ranges],
  )
  const selectionKey = built.selection ? JSON.stringify(built.selection) : null
  const fieldKey =
    active &&
    dataset &&
    selectedVariable &&
    branch?.kind === 'field-2d' &&
    built.selection
      ? `field:${dataset.dataset_id}:${selectedVariable.name}:${selectionKey}`
      : null
  const averageRequest = useMemo(() => {
    if (!built.selection || !submittedDims || submittedDims.length === 0) {
      return null
    }
    return { ...built.selection, reduce_dims: submittedDims }
  }, [built.selection, submittedDims])
  const averageKey =
    active &&
    dataset &&
    selectedVariable &&
    branch?.kind === 'field-2d' &&
    averageRequest
      ? `average:${dataset.dataset_id}:${selectedVariable.name}:${JSON.stringify(averageRequest)}`
      : null

  const fieldQuery = useAbortableQuery(fieldKey, (signal) => {
    if (!dataset || !built.selection) {
      return Promise.reject(new Error('缺少二维场请求参数。'))
    }
    return getVariableData(dataset.dataset_id, built.selection, signal)
  })
  const averageQuery = useAbortableQuery(averageKey, (signal) => {
    if (!dataset || !averageRequest) {
      return Promise.reject(new Error('缺少平均序列请求参数。'))
    }
    return getVariableData(dataset.dataset_id, averageRequest, signal)
  })

  const fieldChart = useMemo(() => {
    const response = fieldQuery.data
    if (!response || !selectedVariable) {
      return { option: null, hasData: false }
    }
    const dims = getVariableDataDims(response)
    const numeric = asNumericMatrix(response.values)
    const hasData = countFiniteMatrixValues(numeric) > 0
    if (dims.length !== 2 || !hasData) {
      return { option: null, hasData }
    }
    const [dim0, dim1] = dims
    const title = response.long_name || selectedVariable.name
    const subtitle = `二维空间场${response.units ? ` · 单位: ${response.units}` : ''}`
    const latDim = roleMapping.lat
    const lonDim = roleMapping.lon
    if (
      latDim &&
      lonDim &&
      latDim !== lonDim &&
      ((dim0 === latDim && dim1 === lonDim) ||
        (dim0 === lonDim && dim1 === latDim))
    ) {
      const coordinate0 = getVariableCoordinate(response, dim0, roleMapping)
      const coordinate1 = getVariableCoordinate(response, dim1, roleMapping)
      const lat = dim0 === latDim ? coordinate0 : coordinate1
      const lon = dim0 === lonDim ? coordinate0 : coordinate1
      const values =
        dim0 === latDim && dim1 === lonDim
          ? numeric
          : transposeMatrix(
              numeric,
              dim1 === latDim ? coordinate1.length : coordinate0.length,
              dim0 === lonDim ? coordinate0.length : coordinate1.length,
            )
      return {
        hasData,
        option: buildSpatialFieldOption({
          lat,
          lon,
          values,
          title,
          subtitle,
          units: response.units,
        }),
      }
    }
    const xValues = getVariableCoordinate(response, dim1, roleMapping)
    const yValues = getVariableCoordinate(response, dim0, roleMapping)
    return {
      hasData,
      option: buildMatrixFieldOption({
        xValues:
          xValues.length > 0
            ? xValues
            : numeric[0]?.map((_, index) => index) ?? [],
        yValues:
          yValues.length > 0 ? yValues : numeric.map((_, index) => index),
        values: numeric,
        xName: dim1,
        yName: dim0,
        title,
        subtitle,
        units: response.units,
      }),
    }
  }, [fieldQuery.data, roleMapping, selectedVariable])

  if (!dataset) {
    return (
      <div className={styles.reservedView}>
        <EmptyState
          title="请先选择数据集"
          description="载入数据集并选择二维变量后，分析视图可绘制空间场与平均序列。"
        />
      </div>
    )
  }
  if (!selectedVariable || !branch) {
    return (
      <div className={styles.reservedView}>
        <EmptyState
          title="请先选择数据变量"
          description="在左侧“变量选择”中选择要分析的数据变量。"
        />
      </div>
    )
  }
  if (branch.kind === 'series') {
    return (
      <div className={styles.reservedView}>
        <EmptyState
          title="一维变量请在图表视图查看序列"
          description="一维变量不提供二维空间场；请切换到“图表视图”。"
        />
      </div>
    )
  }
  if (branch.kind === 'spatial-3d') {
    return (
      <div className={styles.reservedView}>
        <EmptyState
          title="三维变量请使用地图视图或图表视图"
          description="地图视图显示气候态空间场，图表视图显示空间平均序列。"
        />
      </div>
    )
  }
  if (branch.kind === 'unsupported') {
    return (
      <div className={styles.reservedView}>
        <EmptyState
          status="disabled"
          title="当前变量暂不支持分析视图"
          description={branch.message ?? undefined}
        />
      </div>
    )
  }
  if (branch.kind === 'mapping-required') {
    return (
      <div className={styles.reservedView}>
        <EmptyState
          status="in_progress"
          title="请完成维度角色映射"
          description={
            branch.message ??
            '在左侧“维度角色映射”中调整变量维度对应的角色。'
          }
        />
      </div>
    )
  }
  if (!built.selection) {
    return (
      <div className={styles.reservedView}>
        <RequestError message={built.errors[0] ?? '分析视图参数无效。'} />
      </div>
    )
  }

  const reduceOptions = selectedVariable.dimensions.map((dimension) => ({
    label: dimension,
    value: dimension,
  }))
  const averageResponse = averageQuery.data
  const averageDims = averageResponse
    ? getVariableDataDims(averageResponse)
    : []
  const averageIsVector =
    averageResponse !== null &&
    Array.isArray(averageResponse.values) &&
    averageResponse.shape.length >= 1 &&
    averageDims.length >= 1
  const averageTitle = averageResponse
    ? averageResponse.long_name || selectedVariable.name
    : selectedVariable.name

  return (
    <section className={styles.chartPanel} aria-label="二维空间场与平均序列">
      {fieldQuery.loading ? (
        <RequestLoading label="正在加载二维空间场…" />
      ) : fieldQuery.error ? (
        <RequestError
          message={fieldQuery.error.message}
          code={fieldQuery.error.code}
          onRetry={fieldQuery.reload}
        />
      ) : fieldQuery.data ? (
        <>
          <ResultHeader
            title={fieldQuery.data.long_name || selectedVariable.name}
            meta={`二维空间场 · 形状 ${fieldQuery.data.shape.join(' × ')}${fieldQuery.data.units ? ` · 单位 ${fieldQuery.data.units}` : ''}`}
            badges={[fieldQuery.data.cache_hit ? '缓存命中' : '实时切片']}
          />
          {fieldChart.hasData && fieldChart.option ? (
            <EChartBox
              option={fieldChart.option}
              height={370}
              ariaLabel="二维空间场 ECharts 图"
            />
          ) : (
            <EmptyState
              title="没有可绘制的数值"
              description="当前切片内没有有限数值，请调整时间或空间范围。"
            />
          )}
        </>
      ) : (
        <EmptyState
          title="尚未得到空间场结果"
          description="请调整左侧参数或点击“重试”。"
        />
      )}

      <div className={styles.averageSection}>
        <h3 className={styles.averageTitle}>平均序列</h3>
        <p className={styles.averageHint}>
          选择需要求平均的维度（可多选），调用 variable-data(reduce_dims)
          绘制一维平均序列；空间范围使用左侧“空间范围”设置。
        </p>
        <div className={styles.averageControls}>
          <Select
            className={styles.averageSelect}
            mode="multiple"
            size="small"
            aria-label="平均维度选择"
            placeholder="选择要平均的维度"
            value={reduceDims}
            options={reduceOptions}
            onChange={(values) => setReduceDims(values)}
          />
          <AppButton
            size="small"
            variant="primary"
            disabled={reduceDims.length === 0}
            onClick={() => setSubmittedDims([...reduceDims])}
          >
            计算平均序列
          </AppButton>
        </div>

        {submittedDims ? (
          averageQuery.loading ? (
            <RequestLoading label="正在计算平均序列…" />
          ) : averageQuery.error ? (
            <RequestError
              message={averageQuery.error.message}
              code={averageQuery.error.code}
              onRetry={averageQuery.reload}
            />
          ) : averageResponse ? (
            averageIsVector ? (
              <div className={styles.averageResult}>
                <ResultHeader
                  title={`${averageTitle} · 平均序列`}
                  meta={`对 ${submittedDims.join('、')} 求平均${averageResponse.units ? ` · 单位 ${averageResponse.units}` : ''}`}
                  badges={[averageResponse.cache_hit ? '缓存命中' : '新计算']}
                />
                <EChartBox
                  option={buildLineOption({
                    xValues: (() => {
                      const xDimension = averageDims[0]
                      const values = getVariableCoordinate(
                        averageResponse,
                        xDimension,
                        roleMapping,
                      )
                      return values.length > 0
                        ? values
                        : asNumericVector(averageResponse.values).map(
                            (_, index) => index,
                          )
                    })(),
                    yValues: asNumericVector(
                      Array.isArray(averageResponse.values)
                        ? averageResponse.values
                        : [],
                    ),
                    xName: (() => {
                      const xDimension = averageDims[0]
                      const role = getRoleForDimension(
                        roleMapping,
                        xDimension,
                      )
                      return role && role !== xDimension
                        ? `${xDimension} (${role})`
                        : xDimension
                    })(),
                    seriesName: selectedVariable.name,
                    title: `${averageTitle} · 平均序列`,
                    subtitle: `对 ${submittedDims.join('、')} 求平均${averageResponse.units ? ` · 单位: ${averageResponse.units}` : ''}`,
                    units: averageResponse.units,
                  })}
                  height={330}
                  ariaLabel="平均序列 ECharts 图"
                />
              </div>
            ) : (
              <div className={styles.averageScalar} role="status">
                <span className={styles.resultMeta}>平均结果</span>
                <strong>
                  {formatNumberValue(
                    typeof averageResponse.values === 'number'
                      ? averageResponse.values
                      : null,
                    4,
                  )}
                  {averageResponse.units
                    ? ` ${averageResponse.units}`
                    : ''}
                </strong>
              </div>
            )
          ) : (
            <EmptyState
              title="尚未得到平均序列"
              description="请调整平均维度后重试。"
            />
          )
        ) : null}
      </div>
    </section>
  )
}
