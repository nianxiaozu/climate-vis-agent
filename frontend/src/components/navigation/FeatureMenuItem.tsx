import { CheckOutlined } from '@ant-design/icons'
import type { MenuProps } from 'antd'

import type {
  FeatureAvailabilityMap,
  FeatureDefinition,
  ToolbarGroupId,
} from '../../features/registry'
import styles from './navigation.module.css'

export interface FeatureMenuContext {
  availabilityByFeature: FeatureAvailabilityMap
  currentRoute: string
  onFeatureSelect: (feature: FeatureDefinition) => void
}

export function featureMenuItem(
  feature: FeatureDefinition,
  groupId: ToolbarGroupId,
  { availabilityByFeature, currentRoute, onFeatureSelect }: FeatureMenuContext,
): NonNullable<MenuProps['items']>[number] {
  const availability = availabilityByFeature[feature.id]
  const disabled = feature.status !== 'active' || availability?.available === false
  const title = disabled
    ? availability?.reason ?? feature.disabledReason ?? feature.description
    : feature.description
  const isCurrent = !disabled && feature.route === currentRoute

  return {
    key: `${groupId}:${feature.id}`,
    disabled,
    onClick: () => onFeatureSelect(feature),
    label: (
      <span
        className={`${styles.menuLabel} ${isCurrent ? styles.menuLabelCurrent : ''}`}
        title={title}
        aria-current={isCurrent ? 'page' : undefined}
      >
        {feature.label}
        {isCurrent && <CheckOutlined className={styles.currentIcon} aria-hidden="true" />}
      </span>
    ),
  }
}
