import { DownOutlined } from '@ant-design/icons'
import { Dropdown } from 'antd'
import type { MenuProps } from 'antd'

import {
  FEATURE_BY_ID,
  getGroupFeatures,
  type FeatureAvailabilityMap,
  type FeatureDefinition,
  type ToolbarGroupDefinition,
} from '../../features/registry'
import { FeatureMenuLabel, runtimeAvailability } from './FeatureMenuItem'
import { TOOLBAR_GROUP_ICONS } from './toolbarIcons'
import styles from './navigation.module.css'

interface ToolbarGroupProps {
  group: ToolbarGroupDefinition
  availabilityByFeature: FeatureAvailabilityMap
  currentPath: string
  onFeatureSelect: (feature: FeatureDefinition) => void
}

export function ToolbarGroup({
  group,
  availabilityByFeature,
  currentPath,
  onFeatureSelect,
}: ToolbarGroupProps) {
  const features = getGroupFeatures(group.id)
  const Icon = TOOLBAR_GROUP_ICONS[group.id]
  const isCurrent = features.some(
    (feature) => feature.route === currentPath && feature.status === 'active',
  )

  const menu: MenuProps = {
    items: features.map((feature) => {
      const runtime = runtimeAvailability(feature, availabilityByFeature)
      return {
        key: feature.id,
        disabled: feature.status !== 'active' || !runtime.available,
        label: (
          <FeatureMenuLabel
            feature={feature}
            availabilityByFeature={availabilityByFeature}
            currentPath={currentPath}
          />
        ),
      }
    }),
    onClick: ({ key }) => {
      const feature = FEATURE_BY_ID.get(key)
      if (feature?.status === 'active') {
        onFeatureSelect(feature)
      }
    },
  }

  return (
    <Dropdown
      menu={menu}
      trigger={['click']}
      placement="bottomLeft"
      destroyOnHidden
    >
      <button
        type="button"
        className={`${styles.groupTrigger} ${isCurrent ? styles.groupTriggerCurrent : ''}`}
        aria-label={`${group.label}功能菜单`}
        aria-haspopup="menu"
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
