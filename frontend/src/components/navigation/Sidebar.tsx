import {
  MenuFoldOutlined,
  MenuUnfoldOutlined,
} from '@ant-design/icons'
import { useRef, useState, type PointerEvent, type ReactNode } from 'react'

import styles from './navigation.module.css'

const DEFAULT_WIDTH = 240
const MIN_WIDTH = 200
const MAX_WIDTH = 600
const WIDTH_STORAGE_KEY = 'workspace-sidebar-width'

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

function loadStoredWidth(): number {
  if (typeof window === 'undefined') return DEFAULT_WIDTH
  const raw = window.localStorage.getItem(WIDTH_STORAGE_KEY)
  const value = raw === null ? NaN : Number(raw)
  return Number.isFinite(value) ? clamp(value) : DEFAULT_WIDTH
}

function clamp(value: number): number {
  return Math.min(MAX_WIDTH, Math.max(MIN_WIDTH, value))
}

export function Sidebar({ ariaLabel, railIcon, children }: SidebarProps) {
  const [collapsed, setCollapsed] = useState(shouldStartCollapsed)
  const [width, setWidth] = useState(loadStoredWidth)
  const [resizing, setResizing] = useState(false)
  const drag = useRef<{ startX: number; startWidth: number; latest: number } | null>(null)

  function onResizeStart(event: PointerEvent<HTMLDivElement>) {
    if (collapsed) return
    drag.current = { startX: event.clientX, startWidth: width, latest: width }
    setResizing(true)
    event.currentTarget.setPointerCapture(event.pointerId)
  }

  function onResizeMove(event: PointerEvent<HTMLDivElement>) {
    if (!drag.current) return
    // 始终以按下时的初始宽度 + 相对起点的位移计算，保证跟手；不要累加 startWidth。
    const next = clamp(drag.current.startWidth + event.clientX - drag.current.startX)
    drag.current.latest = next
    setWidth(next)
  }

  function onResizeEnd() {
    if (!drag.current) return
    window.localStorage.setItem(WIDTH_STORAGE_KEY, String(drag.current.latest))
    drag.current = null
    setResizing(false)
  }

  return (
    <aside
      className={`${styles.sidebar} ${collapsed ? styles.sidebarCollapsed : ''} ${resizing ? styles.sidebarResizing : ''}`}
      style={collapsed ? undefined : { width, flexBasis: width }}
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
      {!collapsed && (
        <div
          className={styles.sidebarResize}
          role="separator"
          aria-orientation="vertical"
          aria-label="拖动调整侧栏宽度"
          onPointerDown={onResizeStart}
          onPointerMove={onResizeMove}
          onPointerUp={onResizeEnd}
          onPointerCancel={onResizeEnd}
        />
      )}
    </aside>
  )
}
