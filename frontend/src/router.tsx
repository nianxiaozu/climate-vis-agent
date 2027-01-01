import { Link, Navigate, Outlet, useNavigation, type RouteObject } from 'react-router-dom'

import { UserAvatarProvider } from './components/common/UserAvatar'
import { ChatDataProvider } from './features/chat/ChatDataContext'
import { ChatSessionProvider } from './features/chat/ChatSessionContext'
import { DatasetSessionProvider } from './features/workspace/DatasetSessionContext'
import { WorkspaceAnalysisProvider } from './features/workspace/WorkspaceAnalysisContext'
import { HomePage } from './pages/HomePage'
import styles from './route.module.css'

function RouteLayout() {
  const navigation = useNavigation()

  return (
    <DatasetSessionProvider>
      <WorkspaceAnalysisProvider>
        <ChatSessionProvider>
          <ChatDataProvider>
            <UserAvatarProvider>
              {navigation.state === 'loading' && (
                <div className={styles.progress} role="status" aria-label="正在加载页面" />
              )}
              <Outlet />
            </UserAvatarProvider>
          </ChatDataProvider>
        </ChatSessionProvider>
      </WorkspaceAnalysisProvider>
    </DatasetSessionProvider>
  )
}

function PageLoading() {
  return <main className={styles.screen}><p role="status">正在加载页面…</p></main>
}

function PageError() {
  return (
    <main className={styles.screen}>
      <div className={styles.error}>
        <h1>页面暂时无法打开</h1>
        <div className={styles.actions}>
          <button type="button" onClick={() => window.location.reload()}>重新加载</button>
          <Link to="/">返回主页</Link>
        </div>
      </div>
    </main>
  )
}

export const appRoutes: RouteObject[] = [
  {
    Component: RouteLayout,
    HydrateFallback: PageLoading,
    ErrorBoundary: PageError,
    children: [
      { index: true, Component: HomePage },
      { path: 'settings', lazy: async () => ({ Component: (await import('./pages/SettingsPage')).SettingsPage }) },
      {
        lazy: async () => ({ Component: (await import('./components/layout/AppShell')).AppShell }),
        children: [
          {
            lazy: async () => ({ Component: (await import('./features/workspace/WorkspaceLayout')).WorkspaceLayout }),
            children: [{ path: 'workspace', lazy: async () => ({ Component: (await import('./pages/WorkspacePage')).WorkspacePage }) }],
          },
          {
            lazy: async () => ({ Component: (await import('./features/chat/ChatLayout')).ChatLayout }),
            children: [{ path: 'chat', lazy: async () => ({ Component: (await import('./pages/ChatPage')).ChatPage }) }],
          },
        ],
      },
    ],
  },
  {
    path: '*',
    element: <Navigate to="/" replace />,
  },
]
