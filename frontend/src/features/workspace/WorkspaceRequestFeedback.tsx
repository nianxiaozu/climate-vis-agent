import { ReloadOutlined } from '@ant-design/icons'
import { Spin } from 'antd'

import { AppButton } from '../../components/common/AppButton'
import styles from './workspace.module.css'

export function RequestLoading({ label }: { label: string }) {
  return (
    <div className={styles.requestLoading} role="status" aria-live="polite">
      <Spin size="small" />
      <span>{label}</span>
    </div>
  )
}

export function RequestError({
  message,
  code,
  onRetry,
}: {
  message: string
  code?: string
  onRetry?: () => void
}) {
  return (
    <div className={styles.requestError} role="alert">
      <div className={styles.requestErrorCopy}>
        <p className={styles.requestErrorTitle}>{message}</p>
        {code ? <code className={styles.requestErrorCode}>{code}</code> : null}
      </div>
      {onRetry ? (
        <AppButton
          size="small"
          icon={<ReloadOutlined />}
          onClick={onRetry}
        >
          重试
        </AppButton>
      ) : null}
    </div>
  )
}

export function ResultHeader({
  title,
  meta,
  badges,
}: {
  title: string
  meta: string
  badges?: string[]
}) {
  return (
    <div className={styles.resultHeader}>
      <div className={styles.resultTitleCopy}>
        <h3 className={styles.resultTitle}>{title}</h3>
        <p className={styles.resultMeta}>{meta}</p>
      </div>
      {badges && badges.length > 0 ? (
        <div className={styles.resultBadges}>
          {badges.map((badge) => (
            <span className={styles.resultBadge} key={badge}>
              {badge}
            </span>
          ))}
        </div>
      ) : null}
    </div>
  )
}
