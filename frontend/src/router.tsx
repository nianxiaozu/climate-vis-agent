import { Navigate, createBrowserRouter } from 'react-router-dom'

import { AppShell } from './components/layout/AppShell'
import { ChatLayout } from './features/chat/ChatLayout'
import { DatasetSessionProvider } from './features/workspace/DatasetSessionContext'
import { WorkspaceLayout } from './features/workspace/WorkspaceLayout'
import { ChatPage } from './pages/ChatPage'
import { WorkspacePage } from './pages/WorkspacePage'

export const appRoutes = [
  {
    element: (
      <DatasetSessionProvider>
        <AppShell />
      </DatasetSessionProvider>
    ),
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
  {
    path: '/',
    element: <Navigate to="/workspace" replace />,
  },
  {
    path: '*',
    element: <Navigate to="/workspace" replace />,
  },
]

export const router = createBrowserRouter(appRoutes)
