import type { ReactNode } from 'react'

import type { FeatureStatus } from '../../features/registry'
import { FeatureStatusTag } from './FeatureStatusTag'
import styles from './common.module.css'

interface EmptyStateProps {
  title: string
  description?: ReactNode
  status?: FeatureStatus
  icon?: ReactNode
  action?: ReactNode
  compact?: boolean
  className?: string
}

export function EmptyState({
  title,
  description,
  status,
  icon,
  action,
  compact = false,
  className,
}: EmptyStateProps) {
  return (
    <div
      className={`${styles.emptyState} ${compact ? styles.emptyCompact : ''} ${className ?? ''}`}
    >
      {icon ? (
        <span className={styles.emptyIcon} aria-hidden="true">
          {icon}
        </span>
      ) : null}
      <div className={styles.emptyCopy}>
        <div className={styles.emptyTitleRow}>
          <p className={styles.emptyTitle}>{title}</p>
          {status ? <FeatureStatusTag status={status} /> : null}
        </div>
        {description ? (
          <p className={styles.emptyDescription}>{description}</p>
        ) : null}
      </div>
      {action ? <div className={styles.emptyAction}>{action}</div> : null}
    </div>
  )
}
