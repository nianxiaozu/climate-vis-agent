import { Tooltip } from 'antd'
import { useEffect, useRef, useState } from 'react'

import {
  ApiError,
  getApiHealth,
  isAbortError,
} from '../../api/client'
import styles from './layout.module.css'

type ApiState = 'checking' | 'online' | 'offline'

const STATE_LABELS: Record<ApiState, string> = {
  checking: 'API 检查中',
  online: 'API 在线',
  offline: 'API 离线',
}

const STATE_CLASSES: Record<ApiState, string> = {
  checking: styles.apiChecking,
  online: styles.apiOnline,
  offline: styles.apiOffline,
}

export function ApiStatusBadge() {
  const [state, setState] = useState<ApiState>('checking')
  const [detail, setDetail] = useState('')
  const controllerRef = useRef<AbortController | null>(null)

  async function checkApi(): Promise<void> {
    controllerRef.current?.abort()
    const controller = new AbortController()
    controllerRef.current = controller
    setState('checking')
    setDetail('')

    try {
      await getApiHealth(controller.signal)
      if (controllerRef.current === controller) {
        setState('online')
      }
    } catch (error) {
      if (controllerRef.current !== controller || isAbortError(error)) {
        return
      }
      setState('offline')
      setDetail(
        error instanceof ApiError ? error.message : '无法连接后端服务。',
      )
    }
  }

  useEffect(() => {
    void checkApi()
    return () => {
      controllerRef.current?.abort()
    }
  }, [])

  const label = STATE_LABELS[state]
  const tooltip =
    state === 'offline' && detail
      ? `${detail} 点击重新检查。`
      : `${label}，点击重新检查。`

  return (
    <Tooltip title={tooltip}>
      <button
        type="button"
        className={`${styles.apiStatus} ${STATE_CLASSES[state]}`}
        aria-label={`${label}，点击重新检查`}
        onClick={() => void checkApi()}
      >
        <span className={styles.apiDot} aria-hidden="true" />
        <span>{label}</span>
      </button>
    </Tooltip>
  )
}
