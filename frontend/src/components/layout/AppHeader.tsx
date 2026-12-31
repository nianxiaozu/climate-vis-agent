import {
  FolderOutlined,
  RobotOutlined,
} from '@ant-design/icons'
import type { ReactNode } from 'react'
import { Link, useLocation } from 'react-router-dom'

import { ApiStatusBadge } from './ApiStatusBadge'
import styles from './layout.module.css'

export function AppHeader({ children }: { children: ReactNode }) {
  const location = useLocation()
  const isChat = location.pathname.startsWith('/chat')
  const workspaceSearch = typeof location.state?.workspaceSearch === 'string' ? location.state.workspaceSearch : ''
  const agentAction = isChat ? '切换到工作区' : '切换到 Agent'

  return (
    <header className={styles.header}>
      <Link
        to="/"
        viewTransition
        className={styles.brand}
        aria-label="Cliemt Vis Agent 首页"
      >
        <img
          src="/favicon.svg"
          alt=""
          width={22}
          height={22}
          className={styles.brandMark}
        />
        <span className={styles.brandName}>Cliemt Vis Agent</span>
      </Link>

      {children}

      <div className={styles.headerRight}>
        <span className={styles.workspaceIdentity}>
          <FolderOutlined aria-hidden="true" />
          <span>工作区</span>
        </span>
        <ApiStatusBadge />
        <Link
          to={isChat ? { pathname: '/workspace', search: workspaceSearch } : '/chat'}
          state={isChat ? undefined : { workspaceSearch: location.search }}
          viewTransition
          className={`${styles.agentLink} ${isChat ? styles.agentLinkActive : ''}`}
          aria-label="Climate Agent"
          aria-description={agentAction}
          title={agentAction}
        >
          <RobotOutlined aria-hidden="true" />
          <span className={styles.agentLabel}>Climate Agent</span>
        </Link>
      </div>
    </header>
  )
}
