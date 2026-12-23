import { useMemo } from 'react'

import { getRegionalMean, getVariableData } from '../../api/client'
import { EChartBox } from '../../components/charts/EChartBox'
import { EmptyState } from '../../components/common/EmptyState'
import { buildSelectionRequest } from './analysisSelection'
import { buildLineOption, formatNumberValue } from './chartOptions'
import { useDatasetSession } from './DatasetSessionContext'
import { useAbortableQuery } from './useAbortableQuery'
import {
  asNumericVector,
  getRoleForDimension,
  getVariableCoordinate,
  getVariableDataDims,
} from './variableData'
import { useWorkspaceAnalysis } from './WorkspaceAnalysisContext'
import {
  RequestError,
  RequestLoading,
  ResultHeader,
} from './WorkspaceRequestFeedback'
import styles from './workspace.module.css'

export function WorkspaceChartView({ active = true }: { active?: boolean }) {
  const { dataset } = useDatasetSession()
  const { selectedVariable, roleMapping, ranges, branch } =
    useWorkspaceAnalysis()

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
  const seriesKey =
    active &&
    dataset &&
    selectedVariable &&
    branch?.kind === 'series' &&
    built.selection
      ? `series:${dataset.dataset_id}:${selectedVariable.name}:${selectionKey}`
      : null
  const regionalKey =
    active &&
    dataset &&
    selectedVariable &&
    branch?.kind === 'spatial-3d' &&
    built.selection
      ? `regional:${dataset.dataset_id}:${selectedVariable.name}:${selectionKey}`
      : null

  const seriesQuery = useAbortableQuery(seriesKey, (signal) => {
    if (!dataset || !built.selection) {
      return Promise.reject(new Error('缺少序列请求参数。'))
    }
    return getVariableData(dataset.dataset_id, built.selection, signal)
  })
  const regionalQuery = useAbortableQuery(regionalKey, (signal) => {
    if (!dataset || !built.selection) {
      return Promise.reject(new Error('缺少区域平均请求参数。'))
    }
    return getRegionalMean(dataset.dataset_id, built.selection, signal)
  })

  if (!dataset) {
    return (
      <div className={styles.reservedView}>
        <EmptyState
          title="请先选择数据集"
          description="载入数据集并选择变量后，图表视图使用真实后端结果显示 ECharts 折线图。"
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
  if (branch.kind === 'field-2d') {
    return (
      <div className={styles.reservedView}>
        <EmptyState
          title="二维变量请在分析视图查看"
          description="二维变量的空间场与“平均序列”都在“分析视图”中生成。"
        />
      </div>
    )
  }
  if (branch.kind === 'unsupported') {
    return (
      <div className={styles.reservedView}>
        <EmptyState
          status="disabled"
          title="当前变量暂不支持图表视图"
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
            '在左侧“维度角色映射”中为 time、lat、lon 选择实际维度。'
          }
        />
      </div>
    )
  }
  if (!built.selection) {
    return (
      <div className={styles.reservedView}>
        <RequestError message={built.errors[0] ?? '图表视图参数无效。'} />
      </div>
    )
  }

  if (branch.kind === 'series') {
    const query = seriesQuery
    if (query.loading) {
      return (
        <section className={styles.chartPanel}>
          <RequestLoading label="正在加载变量序列…" />
        </section>
      )
    }
    if (query.error) {
      return (
        <section className={styles.chartPanel}>
          <RequestError
            message={query.error.message}
            code={query.error.code}
            onRetry={query.reload}
          />
        </section>
      )
    }
    if (!query.data) {
      return (
        <section className={styles.chartPanel}>
          <EmptyState
            title="尚未得到序列结果"
            description="请调整左侧参数或点击“重试”。"
          />
        </section>
      )
    }
    const response = query.data
    const dims = getVariableDataDims(response)
    const xDim = dims[0] ?? 'index'
    let xValues = getVariableCoordinate(response, xDim, roleMapping)
    const yValues = asNumericVector(response.values)
    if (xValues.length === 0) {
      xValues = yValues.map((_, index) => index)
    }
    const title = response.long_name || selectedVariable.name
    const role = getRoleForDimension(roleMapping, xDim)
    const option = buildLineOption({
      xValues,
      yValues,
      xName: role && role !== xDim ? `${xDim} (${role})` : xDim,
      seriesName: selectedVariable.name,
      title,
      subtitle: `变量序列${response.units ? ` · 单位: ${response.units}` : ''}`,
      units: response.units,
    })
    return (
      <section className={styles.chartPanel} aria-label="变量序列图表">
        <ResultHeader
          title={title}
          meta={`${selectedVariable.name}${response.units ? ` · 单位 ${response.units}` : ''} · 形状 ${response.shape.join(' × ') || '标量'}`}
          badges={[response.cache_hit ? '缓存命中' : '实时切片']}
        />
        <EChartBox
          option={option}
          height={380}
          ariaLabel="一维变量序列 ECharts 图"
        />
      </section>
    )
  }

  const query = regionalQuery
  if (query.loading) {
    return (
      <section className={styles.chartPanel}>
        <RequestLoading label="正在计算区域平均序列…" />
      </section>
    )
  }
  if (query.error) {
    return (
      <section className={styles.chartPanel}>
        <RequestError
          message={query.error.message}
          code={query.error.code}
          onRetry={query.reload}
        />
      </section>
    )
  }
  if (!query.data) {
    return (
      <section className={styles.chartPanel}>
        <EmptyState
          title="尚未得到区域平均结果"
          description="请调整左侧参数或点击“重试”。"
        />
      </section>
    )
  }
  const response = query.data
  const title = response.long_name || selectedVariable.name
  const unitsText = response.units ? ` ${response.units}` : ''
  const option = buildLineOption({
    xValues: response.time,
    yValues: response.values,
    xName: 'time',
    seriesName: selectedVariable.name,
    title,
    subtitle: `气候态空间平均序列 · 整体均值 ${formatNumberValue(response.overall_mean, 2)}${unitsText}`,
    units: response.units,
  })
  return (
    <section className={styles.chartPanel} aria-label="区域平均序列图表">
      <ResultHeader
        title={title}
        meta={`气候态空间平均序列 · 整体均值 ${formatNumberValue(response.overall_mean, 2)}${unitsText} · ${response.time.length} 个时间步`}
        badges={[
          response.cache_hit ? '结果缓存命中' : '新计算',
          response.climatology_cache_hit ? '气候态缓存命中' : '气候态新计算',
        ]}
      />
      <EChartBox
        option={option}
        height={380}
        ariaLabel="区域平均序列 ECharts 图"
      />
    </section>
  )
}
