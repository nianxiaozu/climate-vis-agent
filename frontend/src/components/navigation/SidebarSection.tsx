import { DownOutlined } from '@ant-design/icons'
import { useId, useRef, useState, type KeyboardEvent, type ReactNode } from 'react'

import type { FeatureStatus } from '../../features/registry'
import { FeatureStatusTag } from '../common/FeatureStatusTag'
import styles from './navigation.module.css'
import { useSidebarResize } from './useSidebarResize'

const COLLAPSE_DISTANCE = 64
const DEFAULT_HEIGHT_RATIO = 0.45
const MAX_HEIGHT_RATIO = 0.75
const KEYBOARD_STEP = 16

interface SidebarSectionProps {
  title: string
  status?: FeatureStatus
  docked?: boolean
  fill?: boolean
  heightStorageKey?: string
  defaultHeightRatio?: number
  children: ReactNode
}

function loadHeightRatio(defaultRatio: number, storageKey?: string) {
  if (!storageKey || typeof window === 'undefined') return defaultRatio
  const storedRatio = Number(window.localStorage.getItem(storageKey))
  return storedRatio > 0 && storedRatio <= MAX_HEIGHT_RATIO ? storedRatio : defaultRatio
}

export function SidebarSection({
  title,
  status,
  docked = false,
  fill = false,
  heightStorageKey,
  defaultHeightRatio = DEFAULT_HEIGHT_RATIO,
  children,
}: SidebarSectionProps) {
  const [expanded, setExpanded] = useState(true)
  const [heightRatio, setHeightRatio] = useState(() => loadHeightRatio(defaultHeightRatio, heightStorageKey))
  const sectionRef = useRef<HTMLElement>(null)
  const bodyId = useId()
  const collapsed = docked && !expanded

  function saveHeightRatio(ratio: number) {
    if (heightStorageKey) window.localStorage.setItem(heightStorageKey, String(ratio))
  }

  const resizeHandle = useSidebarResize((event) => {
    const section = sectionRef.current
    const sidebar = section?.closest('aside')
    if (!section || !sidebar) return undefined

    const startHeight = section.getBoundingClientRect().height
    const startY = event.clientY
    let latestRatio: number | undefined
    return {
      move(event) {
        const bounds = sidebar.getBoundingClientRect()
        if (!bounds.height) return
        const snap = bounds.bottom - event.clientY <= COLLAPSE_DISTANCE
        const nextHeight = Math.max(COLLAPSE_DISTANCE, startHeight + startY - event.clientY)
        latestRatio = snap ? undefined : Math.min(MAX_HEIGHT_RATIO, nextHeight / bounds.height)
        setExpanded(!snap)
        setHeightRatio(latestRatio ?? heightRatio)
      },
      finish() {
        if (latestRatio !== undefined) saveHeightRatio(latestRatio)
      },
    }
  })

  function resizeWithKeyboard(event: KeyboardEvent<HTMLDivElement>) {
    if (!['Enter', 'Home', 'End', 'ArrowUp', 'ArrowDown'].includes(event.key)) return
    event.preventDefault()

    if (event.key === 'Enter') {
      setExpanded((current) => !current)
      return
    }
    if (event.key === 'Home') {
      setExpanded(false)
      return
    }

    let nextRatio = MAX_HEIGHT_RATIO
    if (event.key !== 'End') {
      const section = sectionRef.current
      const sidebarHeight = section?.closest('aside')?.getBoundingClientRect().height
      if (!section || !sidebarHeight) return
      const step = event.key === 'ArrowUp' ? KEYBOARD_STEP : -KEYBOARD_STEP
      const nextHeight = section.getBoundingClientRect().height + step
      if (step < 0 && (collapsed || nextHeight <= COLLAPSE_DISTANCE)) {
        setExpanded(false)
        return
      }
      nextRatio = Math.min(MAX_HEIGHT_RATIO, Math.max(COLLAPSE_DISTANCE, nextHeight) / sidebarHeight)
    }

    setExpanded(true)
    setHeightRatio(nextRatio)
    saveHeightRatio(nextRatio)
  }

  return (
    <section
      ref={docked ? sectionRef : undefined}
      className={`${styles.sidebarSection} ${fill ? styles.sidebarSectionFill : ''} ${docked ? styles.sidebarSectionDocked : ''}`}
      style={docked && !collapsed ? { height: `calc((100% + var(--sidebar-top-height)) * ${heightRatio})` } : undefined}
    >
      {docked && (
        <div
          className={styles.sidebarSectionResize}
          role="separator"
          tabIndex={0}
          aria-orientation="horizontal"
          aria-label={`调整${title}高度`}
          aria-controls={bodyId}
          aria-valuemin={0}
          aria-valuemax={MAX_HEIGHT_RATIO * 100}
          aria-valuenow={collapsed ? 0 : Math.round(heightRatio * 100)}
          {...resizeHandle}
          onKeyDown={resizeWithKeyboard}
        />
      )}
      <div className={styles.sidebarSectionHeader}>
        <h2 className={docked ? styles.sidebarSectionHeading : undefined}>
          {docked ? (
            <button type="button" className={styles.sidebarSectionToggle}
              aria-expanded={expanded} aria-controls={bodyId}
              onClick={() => setExpanded((current) => !current)}>
              <DownOutlined className={styles.sidebarSectionChevron} aria-hidden="true" />
              {title}
            </button>
          ) : title}
        </h2>
        {status ? <FeatureStatusTag status={status} /> : null}
      </div>
      <div id={docked ? bodyId : undefined} className={styles.sidebarSectionBody} hidden={collapsed}>
        {children}
      </div>
    </section>
  )
}
