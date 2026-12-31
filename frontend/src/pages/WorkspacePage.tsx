import { useSearchParams } from 'react-router-dom'

import { SPATIAL_VIEW_TITLES, type SpatialAnalysisView as SpatialView, type TimeSeriesView, type WorkspaceView } from '../features/registry'
import { DatasetDataView } from '../features/workspace/DatasetDataView'
import { WorkspaceResultView } from '../features/workspace/WorkspaceResultView'
import { PreprocessView } from '../features/workspace/preprocess/PreprocessView'
import { TimeSeriesAnalysisView } from '../features/workspace/timeseries/TimeSeriesAnalysisView'
import { SpatialAnalysisView } from '../features/workspace/spatial/SpatialAnalysisView'
import styles from '../features/workspace/workspace.module.css'

const VIEW_TITLES: Record<WorkspaceView, string> = {
  data: '数据视图', chart: '图表视图', map: '空间场', preprocess: '预处理',
  summary: '描述统计', 'power-spectrum': '功率谱', wavelet: '小波分析', period: '周期识别', emd: 'EMD 分解',
  ...SPATIAL_VIEW_TITLES,
}

function getView(value: string | null): WorkspaceView {
  if (value === 'analysis') return 'map'
  return value !== null && Object.hasOwn(VIEW_TITLES, value) ? value as WorkspaceView : 'data'
}

function AnalysisView({ view }: { view: Exclude<WorkspaceView, 'data'> }) {
  if (view === 'preprocess') return <PreprocessView />
  if (view === 'chart' || view === 'map') return <WorkspaceResultView view={view} />
  if (Object.hasOwn(SPATIAL_VIEW_TITLES, view)) return <SpatialAnalysisView key={view} view={view as SpatialView} />
  return <TimeSeriesAnalysisView key={view} view={view as TimeSeriesView} />
}

export function WorkspacePage() {
  const [searchParams] = useSearchParams()
  const view = getView(searchParams.get('view'))
  const dataVisible = view === 'data'
  const title = VIEW_TITLES[view]

  return (
    <div className={styles.page}>
      <h1 id="workspace-view-title" className={styles.viewTitle}>{title}</h1>
      <section hidden={!dataVisible} aria-labelledby={dataVisible ? 'workspace-view-title' : undefined}>
        <DatasetDataView />
      </section>
      {view !== 'data' && (
        <section aria-labelledby="workspace-view-title">
          <AnalysisView view={view} />
        </section>
      )}
    </div>
  )
}
