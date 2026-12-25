import { useSearchParams } from 'react-router-dom'

import type { WorkspaceView } from '../features/registry'
import { DatasetDataView } from '../features/workspace/DatasetDataView'
import { WorkspaceResultView } from '../features/workspace/WorkspaceResultView'
import styles from '../features/workspace/workspace.module.css'

function getView(value: string | null): WorkspaceView {
  if (value === 'map' || value === 'analysis') return 'map'
  return value === 'chart' ? 'chart' : 'data'
}

export function WorkspacePage() {
  const [searchParams] = useSearchParams()
  const view = getView(searchParams.get('view'))
  const dataVisible = view === 'data'
  const title = dataVisible ? '数据视图' : view === 'chart' ? '图表视图' : '空间场'

  return (
    <div className={styles.page}>
      <h1 id="workspace-view-title" className={styles.viewTitle}>{title}</h1>
      <section hidden={!dataVisible} aria-labelledby={dataVisible ? 'workspace-view-title' : undefined}>
        <DatasetDataView />
      </section>
      {view !== 'data' && (
        <section aria-labelledby="workspace-view-title">
          <WorkspaceResultView view={view} />
        </section>
      )}
    </div>
  )
}
