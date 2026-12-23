import { useCallback, useEffect, useRef, useState } from 'react'

import { ApiError, isAbortError } from '../../api/client'

export interface RequestError {
  message: string
  code: string
}

interface QueryState<T> {
  key: string | null
  data: T | null
  loading: boolean
  error: RequestError | null
}

export interface AbortableQueryResult<T> {
  data: T | null
  loading: boolean
  error: RequestError | null
  reload: () => void
}

function toRequestError(error: unknown): RequestError {
  if (error instanceof ApiError) {
    return { message: error.message, code: error.code }
  }
  if (error instanceof Error) {
    return { message: error.message, code: 'REQUEST_ERROR' }
  }
  return { message: '计算请求失败，请稍后重试。', code: 'REQUEST_ERROR' }
}

/**
 * 请求 key 变化时自动取消旧请求并忽略其过期结果；reload 触发重试。
 * key 为 null 表示当前无需请求（例如缺少参数或处于不适用视图）。
 */
export function useAbortableQuery<T>(
  key: string | null,
  loader: (signal: AbortSignal) => Promise<T>,
): AbortableQueryResult<T> {
  const [attempt, setAttempt] = useState(0)
  const [state, setState] = useState<QueryState<T>>({
    key: null,
    data: null,
    loading: false,
    error: null,
  })
  const loaderRef = useRef(loader)
  loaderRef.current = loader

  useEffect(() => {
    if (!key) {
      setState({ key: null, data: null, loading: false, error: null })
      return
    }
    const controller = new AbortController()
    setState((previous) => ({
      key,
      data: previous.key === key ? previous.data : null,
      loading: true,
      error: null,
    }))
    void loaderRef
      .current(controller.signal)
      .then((data) => {
        if (controller.signal.aborted) {
          return
        }
        setState({ key, data, loading: false, error: null })
      })
      .catch((caught: unknown) => {
        if (controller.signal.aborted || isAbortError(caught)) {
          return
        }
        setState({
          key,
          data: null,
          loading: false,
          error: toRequestError(caught),
        })
      })
    return () => controller.abort()
  }, [key, attempt])

  const reload = useCallback(() => setAttempt((value) => value + 1), [])

  if (!key) {
    return { data: null, loading: false, error: null, reload }
  }
  if (state.key !== key) {
    return { data: null, loading: true, error: null, reload }
  }
  return { data: state.data, loading: state.loading, error: state.error, reload }
}
