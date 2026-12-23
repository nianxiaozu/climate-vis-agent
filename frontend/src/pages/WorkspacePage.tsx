import { useSearchParams } from 'react-router-dom'

import { WorkspaceViewTabs } from '../features/workspace/WorkspaceViewTabs'
import styles from '../features/workspace/workspace.module.css'

const VIEW_KEYS = new Set(['data', 'map', 'chart', 'analysis'])

export function WorkspacePage() {
  const [searchParams, setSearchParams] = useSearchParams()
  const requestedView = searchParams.get('view')
  const activeView =
    requestedView && VIEW_KEYS.has(requestedView) ? requestedView : 'data'

  function handleViewChange(nextView: string): void {
    const nextParams = new URLSearchParams(searchParams)
    nextParams.set('view', nextView)
    setSearchParams(nextParams, { replace: true })
  }

  return (
    <div className={styles.page}>
      <header className={styles.pageHeader}>
        <div>
          <h1>专业分析工作台</h1>
          <p className={styles.pageDescription}>
            查看数据结构，并使用真实后端结果绘制单变量序列、气候态空间场与区域平均序列。
          </p>
        </div>
      </header>
      <WorkspaceViewTabs value={activeView} onChange={handleViewChange} />
    </div>
  )
}
