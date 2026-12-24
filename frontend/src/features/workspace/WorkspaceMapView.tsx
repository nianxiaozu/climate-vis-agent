import { getClimatology } from '../../api/client'
import { EmptyState } from '../../components/common/EmptyState'
import { useDatasetSession } from './DatasetSessionContext'
import { ContourMap } from './map/ContourMap'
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
  const { selectedVariable, selectionResult, branch } =
    useWorkspaceAnalysis()

  const query = useAbortableQuery(
    dataset?.dataset_id,
    active && branch?.kind === 'spatial-3d' ? selectionResult.selection : null,
    getClimatology,
  )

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
        <EmptyState title="一维变量不提供地图视图" />
      </div>
    )
  }
  if (branch.kind === 'field-2d') {
    return (
      <div className={styles.reservedView}>
        <EmptyState title="二维变量请在分析视图查看空间场" />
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
  if (!selectionResult.selection) {
    return (
      <div className={styles.reservedView}>
        <RequestError message={selectionResult.errors[0] ?? '地图视图参数无效。'} />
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
          />
          <ContourMap field={query.data} label="气候态空间场等值图" />
        </>
      ) : (
        <EmptyState title="尚未生成地图结果" />
      )}
    </section>
  )
}
