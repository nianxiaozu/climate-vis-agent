import type { FeatureStatus } from '../../features/registry'
import styles from './common.module.css'

const STATUS_LABELS: Record<FeatureStatus, string> = {
  active: '可用',
  planned: '计划中',
  in_progress: '开发中',
  disabled: '暂不可用',
}

const STATUS_CLASS_NAMES: Record<FeatureStatus, string> = {
  active: styles.statusActive,
  planned: styles.statusPlanned,
  in_progress: styles.statusInProgress,
  disabled: styles.statusDisabled,
}

interface FeatureStatusTagProps {
  status: FeatureStatus
  label?: string
  hideWhenActive?: boolean
}

export function FeatureStatusTag({
  status,
  label,
  hideWhenActive = false,
}: FeatureStatusTagProps) {
  if (hideWhenActive && status === 'active') {
    return null
  }

  return (
    <span
      className={`${styles.statusTag} ${STATUS_CLASS_NAMES[status]}`}
      data-status={status}
    >
      {label ?? STATUS_LABELS[status]}
    </span>
  )
}
