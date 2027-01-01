import { ConfigProvider } from 'antd'
import zhCN from 'antd/locale/zh_CN'
import { createBrowserRouter, RouterProvider } from 'react-router-dom'

import { appRoutes } from './router'
import { antdTheme } from './theme/antd-theme'

const router = createBrowserRouter(appRoutes)

export function App() {
  return (
    <ConfigProvider locale={zhCN} theme={antdTheme}>
      <RouterProvider router={router} />
    </ConfigProvider>
  )
}
