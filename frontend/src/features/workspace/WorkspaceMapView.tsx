import { useMemo } from 'react'

import { getClimatology } from '../../api/client'
import { EChartBox } from '../../components/charts/EChartBox'
import { EmptyState } from '../../components/common/EmptyState'
import { buildSelectionRequest } from './analysisSelection'
import { buildSpatialFieldOption, countFiniteMatrixValues } from './chartOptions'
import { useDatasetSession } from './DatasetSessionContext'
import { useAbortableQuery } from './useAbortableQuery'
import { useWorkspaceAnalysis } from './WorkspaceAnalysisContext'
import {
  RequestError,
  RequestLoading,
  ResultHeader,
} from './WorkspaceRequestFeedback'
import styles from './workspace.module.css'

export function WorkspaceMapView({ active = true }: { active?: boolean }) {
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

  const canRequest =
    active &&
    dataset !== null &&
    selectedVariable !== null &&
    branch?.kind === 'spatial-3d' &&
    built.selection !== null
  const requestKey =
    canRequest && dataset && selectedVariable && built.selection
      ? `climatology:${dataset.dataset_id}:${selectedVariable.name}:${JSON.stringify(built.selection)}`
      : null

  const query = useAbortableQuery(requestKey, (signal) => {
    if (!dataset || !built.selection) {
      return Promise.reject(new Error('缺少地图请求参数。'))
    }
    return getClimatology(dataset.dataset_id, built.selection, signal)
  })

  const fieldOption = useMemo(() => {
    const data = query.data
    if (!data) {
      return null
    }
    const title = data.long_name || selectedVariable?.name || '气候态空间场'
    return buildSpatialFieldOption({
      lat: data.lat,
      lon: data.lon,
      values: data.values,
      title,
      subtitle: `气候态空间场 · 时间步 ${data.time_count}${data.units ? ` · 单位: ${data.units}` : ''}`,
      units: data.units,
    })
  }, [query.data, selectedVariable])

  if (!dataset) {
    return (
      <div className={styles.reservedView}>
        <EmptyState
          title="请先选择数据集"
          description="从左侧选择数据集并上传后，地图视图可绘制气候态空间场。"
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
          title="一维变量不提供地图视图"
          description="请切换到“图表视图”绘制该一维变量的序列。"
        />
      </div>
    )
  }
  if (branch.kind === 'field-2d') {
    return (
      <div className={styles.reservedView}>
        <EmptyState
          title="二维变量请在分析视图查看空间场"
          description="二维变量在“分析视图”中绘制 ECharts 空间场，并可计算平均序列。"
        />
      </div>
    )
  }
  if (branch.kind === 'unsupported') {
    return (
      <div className={styles.reservedView}>
        <EmptyState
          status="disabled"
          title="当前变量暂不支持地图视图"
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
        <RequestError message={built.errors[0] ?? '地图视图参数无效。'} />
      </div>
    )
  }

  return (
    <section className={styles.chartPanel} aria-label="气候态空间场面板">
      {query.loading ? (
        <RequestLoading label="正在计算气候态空间场…" />
      ) : query.error ? (
        <RequestError
          message={query.error.message}
          code={query.error.code}
          onRetry={query.reload}
        />
      ) : query.data ? (
        <>
          <ResultHeader
            title={
              query.data.long_name || selectedVariable.name || '气候态空间场'
            }
            meta={`时间步 ${query.data.time_count}${query.data.units ? ` · 单位 ${query.data.units}` : ''}`}
            badges={[
              query.data.cache_hit ? '缓存命中' : '新计算',
              ...(query.data.cache_key
                ? [`缓存键 ${query.data.cache_key.slice(0, 8)}`]
                : []),
            ]}
          />
          {countFiniteMatrixValues(query.data.values) === 0 ? (
            <EmptyState
              title="没有可绘制的数值"
              description="当前选择范围内的气候态数值均为空，请调整时间或空间范围后重试。"
            />
          ) : (
            <EChartBox
              option={fieldOption}
              height={380}
              ariaLabel="气候态空间场 ECharts 图"
            />
          )}
        </>
      ) : (
        <EmptyState
          title="尚未生成地图结果"
          description="调整左侧参数或点击“重试”以重新请求后端计算。"
        />
      )}
    </section>
  )
}
