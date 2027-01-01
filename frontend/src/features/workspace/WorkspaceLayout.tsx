import { Outlet, useViewTransitionState } from 'react-router-dom'

import { WorkspaceSidebar } from './WorkspaceSidebar'
import styles from './workspace.module.css'

export function WorkspaceLayout() {
  const workspaceTransition = useViewTransitionState('/workspace')
  const homeTransition = useViewTransitionState('/')
  const chatTransition = useViewTransitionState('/chat')
  const contentTransition = workspaceTransition && !homeTransition && !chatTransition

  return (
    <div className={styles.layout}>
      <WorkspaceSidebar />
      <main className={styles.main} id="main-content" data-workspace-transition={contentTransition ? '' : undefined}>
        <Outlet />
      </main>
    </div>
  )
}
