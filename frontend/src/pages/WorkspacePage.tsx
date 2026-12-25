import { useSearchParams } from 'react-router-dom'

import type { WorkspaceView } from '../features/registry'
import { DatasetDataView } from '../features/workspace/DatasetDataView'
import { WorkspaceResultView } from '../features/workspace/WorkspaceResultView'
import { PreprocessView } from '../features/workspace/preprocess/PreprocessView'
import styles from '../features/workspace/workspace.module.css'

const VIEW_TITLES = { data: '数据视图', chart: '图表视图', map: '空间场', preprocess: '预处理' }

function getView(value: string | null): WorkspaceView {
  if (value === 'map' || value === 'analysis') return 'map'
  if (value === 'preprocess') return value
  return value === 'chart' ? 'chart' : 'data'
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
          {view === 'preprocess' ? <PreprocessView /> : <WorkspaceResultView view={view} />}
        </section>
      )}
    </div>
  )
}
