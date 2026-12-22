import {
  MenuFoldOutlined,
  MenuUnfoldOutlined,
} from '@ant-design/icons'
import { useState, type ReactNode } from 'react'

import styles from './navigation.module.css'

interface SidebarProps {
  ariaLabel: string
  railIcon: ReactNode
  children: ReactNode
}

function shouldStartCollapsed(): boolean {
  return (
    typeof window !== 'undefined' &&
    typeof window.matchMedia === 'function' &&
    window.matchMedia('(max-width: 1120px)').matches
  )
}

export function Sidebar({ ariaLabel, railIcon, children }: SidebarProps) {
  const [collapsed, setCollapsed] = useState(shouldStartCollapsed)

  return (
    <aside
      className={`${styles.sidebar} ${collapsed ? styles.sidebarCollapsed : ''}`}
      aria-label={ariaLabel}
    >
      <div className={styles.sidebarTop}>
        <button
          type="button"
          className={styles.sidebarToggle}
          aria-label={collapsed ? '展开侧边栏' : '折叠侧边栏'}
          aria-expanded={!collapsed}
          title={collapsed ? '展开侧边栏' : '折叠侧边栏'}
          onClick={() => setCollapsed((value) => !value)}
        >
          {collapsed ? <MenuUnfoldOutlined /> : <MenuFoldOutlined />}
        </button>
      </div>
      {collapsed ? (
        <div className={styles.sidebarRailIcon} aria-hidden="true">
          {railIcon}
        </div>
      ) : (
        <div className={styles.sidebarContent}>{children}</div>
      )}
    </aside>
  )
}
