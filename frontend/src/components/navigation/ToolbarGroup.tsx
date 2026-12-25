import { DownOutlined } from '@ant-design/icons'
import { Dropdown } from 'antd'
import {
  getGroupFeatures,
  type ToolbarGroupDefinition,
} from '../../features/registry'
import { featureMenuItem, type FeatureMenuContext } from './FeatureMenuItem'
import { TOOLBAR_GROUP_ICONS } from './toolbarIcons'
import styles from './navigation.module.css'

interface ToolbarGroupProps extends FeatureMenuContext {
  group: ToolbarGroupDefinition
}

export function ToolbarGroup({
  group,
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
