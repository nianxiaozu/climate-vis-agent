import { useState } from 'react'

import { WorkspaceViewTabs } from '../features/workspace/WorkspaceViewTabs'
import styles from '../features/workspace/workspace.module.css'

export function WorkspacePage() {
  const [activeView, setActiveView] = useState('data')

  return (
    <div className={styles.page}>
      <header className={styles.pageHeader}>
        <div>
          <h1>专业分析工作台</h1>
          <p className={styles.pageDescription}>
            查看数据集结构，后续可在这里进行时序、空间和对比分析。
          </p>
        </div>
      </header>
      <WorkspaceViewTabs value={activeView} onChange={setActiveView} />
    </div>
  )
}
