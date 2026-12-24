import { useCallback, useEffect, useMemo, useState } from 'react'

import { ApiError } from '../../api/client'

export interface RequestError {
  message: string
  code: string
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

/** 仅在可见视图传入有效参数。请求函数和参数对象在输入不变时保持稳定。 */
export function useAbortableQuery<P, T>(
  datasetId: string | undefined,
  params: P | null,
  load: (datasetId: string, params: P, signal: AbortSignal) => Promise<T>,
): AbortableQueryResult<T> {
  const [attempt, setAttempt] = useState(0)
  const reload = useCallback(() => setAttempt((value) => value + 1), [])
  const query = useMemo(
    () => datasetId && params !== null ? { datasetId, params, load, attempt } : null,
    [datasetId, params, load, attempt],
  )
  const [result, setResult] = useState<{
    query: typeof query
    data: T | null
    error: RequestError | null
  } | null>(null)

  useEffect(() => {
    if (!query) {
      setResult(null)
      return
    }
    const controller = new AbortController()
    const { signal } = controller
    void query.load(query.datasetId, query.params, signal)
      .then((data) => {
        if (!signal.aborted) setResult({ query, data, error: null })
      })
      .catch((error: unknown) => {
        if (!signal.aborted) setResult({ query, data: null, error: toRequestError(error) })
      })
    return () => controller.abort()
  }, [query])

  if (!query || result?.query !== query) {
    return { data: null, loading: query !== null, error: null, reload }
  }
  return { data: result.data, loading: false, error: result.error, reload }
}
