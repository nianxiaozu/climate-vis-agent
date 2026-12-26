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

  return (
    <header className={styles.header}>
      <Link
        to="/workspace"
        className={styles.brand}
        aria-label="Cliemt Vis Agent 工作台"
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
          to="/chat"
          className={`${styles.agentLink} ${isChat ? styles.agentLinkActive : ''}`}
          aria-label="Climate Agent"
          aria-current={isChat ? 'page' : undefined}
          title="Climate Agent"
        >
          <RobotOutlined aria-hidden="true" />
          <span className={styles.agentLabel}>Climate Agent</span>
        </Link>
      </div>
    </header>
  )
}
