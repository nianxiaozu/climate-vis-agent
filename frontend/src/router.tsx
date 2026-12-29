import { Navigate, createBrowserRouter } from 'react-router-dom'

import { AppShell } from './components/layout/AppShell'
import { ChatDataProvider } from './features/chat/ChatDataContext'
import { ChatLayout } from './features/chat/ChatLayout'
import { ChatSessionProvider } from './features/chat/ChatSessionContext'
import { DatasetSessionProvider } from './features/workspace/DatasetSessionContext'
import { WorkspaceAnalysisProvider } from './features/workspace/WorkspaceAnalysisContext'
import { WorkspaceLayout } from './features/workspace/WorkspaceLayout'
import { ChatPage } from './pages/ChatPage'
import { WorkspacePage } from './pages/WorkspacePage'

export const appRoutes = [
  {
    element: (
      <DatasetSessionProvider>
        <WorkspaceAnalysisProvider>
          <ChatSessionProvider>
            <ChatDataProvider>
              <AppShell />
            </ChatDataProvider>
          </ChatSessionProvider>
        </WorkspaceAnalysisProvider>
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
