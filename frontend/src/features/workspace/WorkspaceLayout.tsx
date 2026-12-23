import { DatabaseOutlined } from '@ant-design/icons'
import { Outlet } from 'react-router-dom'

import { Sidebar } from '../../components/navigation/Sidebar'
import { WorkspaceAnalysisProvider } from './WorkspaceAnalysisContext'
import { WorkspaceSidebar } from './WorkspaceSidebar'
import styles from './workspace.module.css'

export function WorkspaceLayout() {
  return (
    <WorkspaceAnalysisProvider>
      <div className={styles.layout}>
        <Sidebar
          ariaLabel="工作台侧栏"
          railIcon={<DatabaseOutlined />}
        >
          <WorkspaceSidebar />
        </Sidebar>
        <main className={styles.main} id="main-content">
          <Outlet />
        </main>
      </div>
    </WorkspaceAnalysisProvider>
  )
}
