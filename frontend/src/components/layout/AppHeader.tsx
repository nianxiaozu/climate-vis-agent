import {
  FolderOutlined,
  MessageOutlined,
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
  const destination = isChat ? '数据工作台' : 'Climate Agent'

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
          width={24}
          height={24}
          className={styles.brandMark}
        />
        <span className={styles.brandName}>Cliemt Vis Agent</span>
      </Link>

      {children}

      <div className={styles.headerRight}>
        <span className={styles.workspaceIdentity}>
          {isChat ? <MessageOutlined aria-hidden="true" /> : <FolderOutlined aria-hidden="true" />}
          <span>{isChat ? '对话' : '工作区'}</span>
        </span>
        <ApiStatusBadge />
        <Link
          to={isChat ? { pathname: '/workspace', search: workspaceSearch } : '/chat'}
          state={isChat ? undefined : { workspaceSearch: location.search }}
          viewTransition
          className={styles.modeLink}
          aria-label={destination}
          aria-description={agentAction}
          title={agentAction}
        >
          {isChat ? <FolderOutlined aria-hidden="true" /> : <RobotOutlined aria-hidden="true" />}
          <span className={styles.modeLabel}>{destination}</span>
        </Link>
      </div>
    </header>
  )
}
