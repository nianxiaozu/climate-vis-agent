import { Outlet } from 'react-router-dom'

import { ChatSidebar } from './ChatSidebar'
import styles from './chat.module.css'

export function ChatLayout() {
  return (
    <div className={styles.layout}>
      <ChatSidebar />
      <main className={styles.main} id="main-content">
        <Outlet />
      </main>
    </div>
  )
}
