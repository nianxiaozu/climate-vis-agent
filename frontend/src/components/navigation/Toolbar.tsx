import { DownOutlined, EllipsisOutlined } from '@ant-design/icons'
import { Dropdown } from 'antd'
import type { MenuProps } from 'antd'
import { useLayoutEffect, useRef, useState } from 'react'

import {
  TOOLBAR_GROUPS,
  getGroupFeatures,
  type ToolbarGroupId,
} from '../../features/registry'
import { featureMenuItem, type FeatureMenuContext } from './FeatureMenuItem'
import { computeVisibleGroupCount } from './overflow'
import { ToolbarGroup, ToolbarGroupMeasure, type ToolbarMenuControls } from './ToolbarGroup'
import styles from './navigation.module.css'

const TOOLBAR_GAP = 2
type ToolbarMenuId = ToolbarGroupId | 'more'

export function Toolbar({ onFeatureSelect, ...menuState }: FeatureMenuContext) {
  const [visibleCount, setVisibleCount] = useState(TOOLBAR_GROUPS.length)
  const [openMenu, setOpenMenu] = useState<ToolbarMenuId | null>(null)
  const rowRef = useRef<HTMLDivElement>(null)
  const measureRef = useRef<HTMLDivElement>(null)
  const moreMeasureRef = useRef<HTMLSpanElement>(null)
  const menuContext: FeatureMenuContext = {
    ...menuState,
    onFeatureSelect(feature) {
      setOpenMenu(null)
      onFeatureSelect(feature)
    },
  }

  useLayoutEffect(() => {
    const row = rowRef.current
    const measureRow = measureRef.current
    if (!row || !measureRow) {
      return
    }

    const measure = () => {
      let nextCount = TOOLBAR_GROUPS.length
      if (row.clientWidth > 0) {
        const groupWidths = Array.from(
          measureRow.querySelectorAll<HTMLElement>('[data-measure-group]'),
        ).map((element) => element.getBoundingClientRect().width)
        const moreWidth = moreMeasureRef.current?.getBoundingClientRect().width ?? 0
        nextCount = computeVisibleGroupCount(groupWidths, row.clientWidth, TOOLBAR_GAP, moreWidth)
      }
      setVisibleCount(nextCount)
      setOpenMenu((current) => {
        if (current === null) return null
        const stillVisible = current === 'more'
          ? nextCount < TOOLBAR_GROUPS.length
          : TOOLBAR_GROUPS.slice(0, nextCount).some(({ id }) => id === current)
        return stillVisible ? current : null
      })
    }

    measure()
    const resizeObserver = new ResizeObserver(measure)
    resizeObserver.observe(row)
    window.addEventListener('resize', measure)
    return () => {
      resizeObserver.disconnect()
      window.removeEventListener('resize', measure)
    }
  }, [])

  const visibleGroups = TOOLBAR_GROUPS.slice(0, visibleCount)
  const overflowGroups = TOOLBAR_GROUPS.slice(visibleCount)

  function menuControls(id: ToolbarMenuId): ToolbarMenuControls {
    const open = openMenu === id
    return {
      dropdown: {
        open,
        onOpenChange(nextOpen) {
          setOpenMenu((current) => {
            if (nextOpen) return id
            return current === id ? null : current
          })
        },
        // 下拉框退出动画期间立即隐藏旧菜单。
        styles: open ? undefined : { root: { visibility: 'hidden' } },
      },
      trigger: {
        'aria-expanded': open,
        onPointerEnter(event) {
          if (event.pointerType === 'mouse') {
            setOpenMenu((current) => current === null ? null : id)
          }
        },
      },
    }
  }

  const moreControls = menuControls('more')
  const overflowMenu: MenuProps = {
    items: overflowGroups.map((group) => ({
      type: 'group' as const,
      key: `group-${group.id}`,
      label: group.label,
      children: getGroupFeatures(group.id).map((feature) =>
        featureMenuItem(feature, group.id, menuContext),
      ),
    })),
  }

  return (
    <nav className={styles.toolbar} aria-label="功能工具栏">
      <div ref={rowRef} className={styles.toolbarRow}>
        <div ref={measureRef} className={styles.measureRow} aria-hidden="true">
          {TOOLBAR_GROUPS.map((group) => (
            <ToolbarGroupMeasure key={group.id} group={group} />
          ))}
          <span
            ref={moreMeasureRef}
            className={`${styles.moreButton} ${styles.moreMeasure}`}
            data-measure-more
            aria-hidden="true"
          >
            <EllipsisOutlined />
            <span>更多</span>
            <DownOutlined className={styles.chevron} />
          </span>
        </div>

        <div className={styles.groupList}>
          {visibleGroups.map((group) => (
            <ToolbarGroup
              key={group.id}
              group={group}
              controls={menuControls(group.id)}
              {...menuContext}
            />
          ))}
          {overflowGroups.length > 0 ? (
            <Dropdown
              menu={overflowMenu}
              trigger={['click']}
              placement="bottomRight"
              destroyOnHidden
              {...moreControls.dropdown}
            >
              <button
                type="button"
                className={styles.moreButton}
                aria-label="更多功能"
                aria-haspopup="menu"
                {...moreControls.trigger}
              >
                <EllipsisOutlined />
                <span>更多</span>
                <DownOutlined className={styles.chevron} />
              </button>
            </Dropdown>
          ) : null}
        </div>
      </div>
    </nav>
  )
}
