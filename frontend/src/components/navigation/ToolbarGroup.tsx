import { DownOutlined } from '@ant-design/icons'
import { Dropdown, type DropdownProps } from 'antd'
import type { ComponentProps } from 'react'
import {
  getGroupFeatures,
  type ToolbarGroupDefinition,
} from '../../features/registry'
import { featureMenuItem, type FeatureMenuContext } from './FeatureMenuItem'
import { TOOLBAR_GROUP_ICONS } from './toolbarIcons'
import styles from './navigation.module.css'

export interface ToolbarMenuControls {
  dropdown: Pick<DropdownProps, 'open' | 'onOpenChange' | 'styles'>
  trigger: Pick<ComponentProps<'button'>, 'aria-expanded' | 'onPointerEnter'>
}

interface ToolbarGroupProps extends FeatureMenuContext {
  group: ToolbarGroupDefinition
  controls: ToolbarMenuControls
}

export function ToolbarGroup({
  group,
  controls,
  ...menuContext
}: ToolbarGroupProps) {
  const features = getGroupFeatures(group.id)
  const Icon = TOOLBAR_GROUP_ICONS[group.id]
  const isCurrent = features.some(
    (feature) => feature.route === menuContext.currentRoute && feature.status === 'active',
  )
  const items = features.map((feature) => featureMenuItem(feature, group.id, menuContext))

  return (
    <Dropdown
      menu={{ items }}
      trigger={['click']}
      placement="bottomLeft"
      destroyOnHidden
      {...controls.dropdown}
    >
      <button
        type="button"
        className={`${styles.groupTrigger} ${isCurrent ? styles.groupTriggerCurrent : ''}`}
        aria-label={`${group.label}功能菜单`}
        aria-haspopup="menu"
        {...controls.trigger}
      >
        <Icon className={styles.groupIcon} />
        <span>{group.label}</span>
        <DownOutlined className={styles.chevron} />
      </button>
    </Dropdown>
  )
}

export function ToolbarGroupMeasure({
  group,
}: {
  group: ToolbarGroupDefinition
}) {
  const Icon = TOOLBAR_GROUP_ICONS[group.id]
  return (
    <span
      className={`${styles.groupTrigger} ${styles.groupTriggerMeasure}`}
      data-measure-group
      aria-hidden="true"
    >
      <Icon className={styles.groupIcon} />
      <span>{group.label}</span>
      <DownOutlined className={styles.chevron} />
    </span>
  )
}
