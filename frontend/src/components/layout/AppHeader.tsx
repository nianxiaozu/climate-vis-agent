import {
  FolderOutlined,
  RobotOutlined,
} from '@ant-design/icons'
import { Link, useLocation } from 'react-router-dom'

import { ApiStatusBadge } from './ApiStatusBadge'
import styles from './layout.module.css'

export function AppHeader() {
  const location = useLocation()
  const isChat = location.pathname.startsWith('/chat')

  return (
    <header className={styles.header}>
      <div className={styles.headerInner}>
        <div className={styles.headerLeft}>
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
          <span className={styles.headerDivider} aria-hidden="true" />
          <span className={styles.workspaceIdentity}>
            <FolderOutlined aria-hidden="true" />
            <span className={styles.workspacePrefix}>工作区</span>
            <span>PaleoVis 2.0</span>
          </span>
        </div>

        <div className={styles.headerRight}>
          <ApiStatusBadge />
          <Link
            to="/chat"
            className={`${styles.agentLink} ${isChat ? styles.agentLinkActive : ''}`}
            aria-current={isChat ? 'page' : undefined}
          >
            <RobotOutlined aria-hidden="true" />
            <span>Climate Agent</span>
          </Link>
        </div>
      </div>
    </header>
  )
}
