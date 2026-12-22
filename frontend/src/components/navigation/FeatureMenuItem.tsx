import { CheckOutlined } from '@ant-design/icons'

import type {
  FeatureAvailabilityMap,
  FeatureDefinition,
} from '../../features/registry'
import { FeatureStatusTag } from '../common/FeatureStatusTag'
import styles from './navigation.module.css'

interface FeatureMenuLabelProps {
  feature: FeatureDefinition
  availabilityByFeature: FeatureAvailabilityMap
  currentPath: string
}

export function runtimeAvailability(
  feature: FeatureDefinition,
  availabilityByFeature: FeatureAvailabilityMap,
) {
  if (feature.status !== 'active') {
    return { available: false, reason: feature.disabledReason }
  }
  return availabilityByFeature[feature.id] ?? { available: true }
}

export function FeatureMenuLabel({
  feature,
  availabilityByFeature,
  currentPath,
}: FeatureMenuLabelProps) {
  const runtime = runtimeAvailability(feature, availabilityByFeature)
  const status =
    feature.status !== 'active'
      ? feature.status
      : runtime.available
        ? undefined
        : 'disabled'
  const reason = runtime.available
    ? feature.description
    : (runtime.reason ?? feature.disabledReason ?? '当前不可用')
  const isCurrent = feature.route === currentPath && feature.status === 'active'

  return (
    <span
      className={`${styles.menuLabel} ${isCurrent ? styles.menuLabelCurrent : ''}`}
      title={reason}
    >
      <span className={styles.menuLabelText}>{feature.label}</span>
      {status ? <FeatureStatusTag status={status} /> : null}
      {isCurrent ? (
        <CheckOutlined className={styles.currentIcon} aria-hidden="true" />
      ) : null}
    </span>
  )
}
