import {
  MenuFoldOutlined,
  MenuUnfoldOutlined,
} from '@ant-design/icons'
import { useRef, useState, type ReactNode } from 'react'

import styles from './navigation.module.css'
import { useSidebarResize } from './useSidebarResize'

const DEFAULT_WIDTH = 240
const MIN_WIDTH = 200
const MAX_WIDTH = 600
const COLLAPSE_DISTANCE = 72
const WIDTH_STORAGE_KEY = 'workspace-sidebar-width'

interface SidebarProps {
  ariaLabel: string
  title: string
  railIcon: ReactNode
  children: ReactNode
  dockedPanel: ReactNode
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

export function Sidebar({ ariaLabel, title, railIcon, children, dockedPanel }: SidebarProps) {
  const [collapsed, setCollapsed] = useState(shouldStartCollapsed)
  const [width, setWidth] = useState(loadStoredWidth)
  const toggle = useRef<HTMLButtonElement>(null)
  const resizeHandle = useSidebarResize((event) => {
    if (collapsed) return undefined
    const bounds = event.currentTarget.closest('aside')?.getBoundingClientRect()
    const left = bounds?.left ?? 0
    const startWidth = bounds?.width || width
    const startX = event.clientX
    let latestWidth: number | undefined

    return {
      move(event) {
        const snap = event.clientX - left <= COLLAPSE_DISTANCE
        latestWidth = snap ? undefined : clamp(startWidth + event.clientX - startX)
        setCollapsed(snap)
        setWidth(latestWidth ?? width)
      },
      finish() {
        if (latestWidth !== undefined) localStorage.setItem(WIDTH_STORAGE_KEY, String(latestWidth))
      },
    }
  })
  const resizing = resizeHandle['data-sidebar-resizing']

  return (
    <>
      <aside
        className={`${styles.sidebar} ${collapsed ? styles.sidebarCollapsed : ''} ${resizing ? styles.sidebarResizing : ''}`}
        style={collapsed ? undefined : { width, flexBasis: width }}
        aria-label={ariaLabel}
      >
        <div className={styles.sidebarHeader}>
          {!collapsed && <h2>{title}</h2>}
          <button
            ref={toggle}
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
          <>
            <div className={styles.sidebarContent}>{children}</div>
            {dockedPanel}
          </>
        )}
        {(!collapsed || resizing) && (
          <div
            className={styles.sidebarResize}
            role="separator"
            aria-orientation="vertical"
            aria-label="拖动调整侧栏宽度"
            {...resizeHandle}
          />
        )}
      </aside>
      {!collapsed && (
        <button type="button" className={styles.sidebarBackdrop} aria-label="关闭侧边栏"
          style={{ insetInlineStart: `min(${width}px, calc(100% - var(--sidebar-collapsed-width)))` }}
          onClick={() => { setCollapsed(true); toggle.current?.focus() }} />
      )}
    </>
  )
}
