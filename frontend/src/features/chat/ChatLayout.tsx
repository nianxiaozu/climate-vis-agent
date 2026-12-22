import { MessageOutlined } from '@ant-design/icons'
import { Outlet } from 'react-router-dom'

import { Sidebar } from '../../components/navigation/Sidebar'
import { ChatSidebar } from './ChatSidebar'
import styles from './chat.module.css'

export function ChatLayout() {
  return (
    <div className={styles.layout}>
      <Sidebar ariaLabel="对话侧栏" railIcon={<MessageOutlined />}>
        <ChatSidebar />
      </Sidebar>
      <main className={styles.main} id="main-content">
        <Outlet />
      </main>
    </div>
  )
}
