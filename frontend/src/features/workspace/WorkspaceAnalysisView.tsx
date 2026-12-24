import { useEffect, useMemo, useState } from 'react'
import { Select } from 'antd'

import { getVariableData } from '../../api/client'
import { EChartBox } from '../../components/charts/EChartBox'
import { AppButton } from '../../components/common/AppButton'
import { EmptyState } from '../../components/common/EmptyState'
import {
  buildLineOption,
  buildMatrixFieldOption,
  countFiniteMatrixValues,
  formatNumberValue,
} from './chartOptions'
import { ContourMap } from './map/ContourMap'
import { useDatasetSession } from './DatasetSessionContext'
import { useAbortableQuery } from './useAbortableQuery'
import {
  asNumericMatrix,
  asNumericVector,
  dimensionLabel,
  getVariableCoordinate,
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
  const { selectedVariable, roleMapping, selectionResult, branch } =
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

  const fieldRequest =
    active && branch?.kind === 'field-2d' ? selectionResult.selection : null
  const averageRequest = useMemo(
    () => fieldRequest && submittedDims
      ? { ...fieldRequest, reduce_dims: submittedDims }
      : null,
    [fieldRequest, submittedDims],
  )
  const fieldQuery = useAbortableQuery(dataset?.dataset_id, fieldRequest, getVariableData)
  const averageQuery = useAbortableQuery(dataset?.dataset_id, averageRequest, getVariableData)

  const fieldChart = useMemo(() => {
    const response = fieldQuery.data
    if (!response || !selectedVariable) {
      return { option: null }
    }
    const dims = response.dims
    const numeric = asNumericMatrix(response.values)
    const hasData = countFiniteMatrixValues(numeric) > 0
    if (dims.length !== 2 || !hasData) {
      return { option: null }
    }
    const [dim0, dim1] = dims
    const title = response.long_name || selectedVariable.name
    const latDim = roleMapping.lat
    const lonDim = roleMapping.lon
    if (
      latDim &&
      lonDim &&
      latDim !== lonDim &&
      ((dim0 === latDim && dim1 === lonDim) ||
        (dim0 === lonDim && dim1 === latDim))
    ) {
      const lat = getVariableCoordinate(response, latDim)
      const lon = getVariableCoordinate(response, lonDim)
      const values = dim0 === latDim
        ? numeric
        : transposeMatrix(numeric, lat.length, lon.length)
      return { field: { lat, lon, values, units: response.units } }
    }
    return {
      option: buildMatrixFieldOption({
        xValues: getVariableCoordinate(response, dim1),
        yValues: getVariableCoordinate(response, dim0),
        values: numeric,
        xName: dim1,
        yName: dim0,
        title,
        units: response.units,
      }),
    }
  }, [fieldQuery.data, roleMapping, selectedVariable])

  if (!dataset) {
    return (
      <div className={styles.reservedView}>
        <EmptyState title="请先选择数据集" />
      </div>
    )
  }
  if (!selectedVariable || !branch) {
    return (
      <div className={styles.reservedView}>
        <EmptyState title="请先选择数据变量" />
      </div>
    )
  }
  if (branch.kind === 'series') {
    return (
      <div className={styles.reservedView}>
        <EmptyState title="一维变量请在图表视图查看序列" />
      </div>
    )
  }
  if (branch.kind === 'spatial-3d') {
    return (
      <div className={styles.reservedView}>
        <EmptyState title="三维变量请使用地图视图或图表视图" />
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
  if (!selectionResult.selection) {
    return (
      <div className={styles.reservedView}>
        <RequestError message={selectionResult.errors[0] ?? '分析视图参数无效。'} />
      </div>
    )
  }

  const reduceOptions = selectedVariable.dimensions.map((dimension) => ({
    label: dimension,
    value: dimension,
  }))
  const averageResponse = averageQuery.data
  const averageDimension = averageResponse?.dims[0]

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
          />
          {fieldChart.field ? (
            <ContourMap field={fieldChart.field} label="二维空间场等值图" />
          ) : fieldChart.option ? (
            <EChartBox
              option={fieldChart.option}
              height={370}
              ariaLabel="二维空间场 ECharts 图"
            />
          ) : (
            <EmptyState title="没有可绘制的数值" />
          )}
        </>
      ) : (
        <EmptyState title="尚未得到空间场结果" />
      )}

      <div className={styles.averageSection}>
        <h3 className={styles.averageTitle}>平均序列</h3>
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
            averageDimension ? (
              <div className={styles.averageResult}>
                <p className={styles.resultMeta}>对 {submittedDims.join('、')} 求平均</p>
                <EChartBox
                  option={buildLineOption({
                    xValues: getVariableCoordinate(averageResponse, averageDimension),
                    yValues: asNumericVector(averageResponse.values),
                    xName: dimensionLabel(roleMapping, averageDimension),
                    seriesName: selectedVariable.name,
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
                  {formatNumberValue(averageResponse.values)}
                  {averageResponse.units
                    ? ` ${averageResponse.units}`
                    : ''}
                </strong>
              </div>
            )
          ) : (
            <EmptyState title="尚未得到平均序列" />
          )
        ) : null}
      </div>
    </section>
  )
}
