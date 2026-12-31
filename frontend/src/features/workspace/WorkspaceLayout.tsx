import { DatabaseOutlined } from '@ant-design/icons'
import { Outlet, useViewTransitionState } from 'react-router-dom'

import { Sidebar } from '../../components/navigation/Sidebar'
import { WorkspaceSidebar } from './WorkspaceSidebar'
import styles from './workspace.module.css'

export function WorkspaceLayout() {
  const workspaceTransition = useViewTransitionState('/workspace')
  const homeTransition = useViewTransitionState('/')
  const chatTransition = useViewTransitionState('/chat')
  const contentTransition = workspaceTransition && !homeTransition && !chatTransition

  return (
    <div className={styles.layout}>
      <Sidebar ariaLabel="工作台侧栏" railIcon={<DatabaseOutlined />}>
        <WorkspaceSidebar />
      </Sidebar>
      <main className={styles.main} id="main-content" data-workspace-transition={contentTransition ? '' : undefined}>
        <Outlet />
      </main>
    </div>
  )
}
