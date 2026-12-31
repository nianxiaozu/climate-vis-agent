import { Navigate, Outlet, createBrowserRouter, type RouteObject } from 'react-router-dom'

import { UserAvatarProvider } from './components/common/UserAvatar'
import { AppShell } from './components/layout/AppShell'
import { ChatDataProvider } from './features/chat/ChatDataContext'
import { ChatLayout } from './features/chat/ChatLayout'
import { ChatSessionProvider } from './features/chat/ChatSessionContext'
import { DatasetSessionProvider } from './features/workspace/DatasetSessionContext'
import { WorkspaceAnalysisProvider } from './features/workspace/WorkspaceAnalysisContext'
import { WorkspaceLayout } from './features/workspace/WorkspaceLayout'
import { ChatPage } from './pages/ChatPage'
import { HomePage } from './pages/HomePage'
import { SettingsPage } from './pages/SettingsPage'
import { WorkspacePage } from './pages/WorkspacePage'

export const appRoutes: RouteObject[] = [
  {
    element: (
      <DatasetSessionProvider>
        <WorkspaceAnalysisProvider>
          <ChatSessionProvider>
            <ChatDataProvider>
              <UserAvatarProvider><Outlet /></UserAvatarProvider>
            </ChatDataProvider>
          </ChatSessionProvider>
        </WorkspaceAnalysisProvider>
      </DatasetSessionProvider>
    ),
    children: [
      { index: true, element: <HomePage /> },
      { path: 'settings', element: <SettingsPage /> },
      {
        element: <AppShell />,
        children: [
          {
            element: <WorkspaceLayout />,
            children: [{ path: 'workspace', element: <WorkspacePage /> }],
          },
          {
            element: <ChatLayout />,
            children: [{ path: 'chat', element: <ChatPage /> }],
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

export const router = createBrowserRouter(appRoutes)
