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
}: {
  title: string
  meta: string
}) {
  return (
    <header>
      <h3 className={styles.resultTitle}>{title}</h3>
      <p className={styles.resultMeta}>{meta}</p>
    </header>
  )
}
