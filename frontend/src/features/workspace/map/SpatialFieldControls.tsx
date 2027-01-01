import { Input } from 'antd'
import { useState, type FormEvent } from 'react'

import type { RangeBound, SpatialFieldMethod } from '../../../api/types'
import { AppButton } from '../../../components/common/AppButton'
import { parseRangePair } from '../analysisSelection'
import styles from './map.module.css'

export const FIELD_LABELS: Record<SpatialFieldMethod, string> = {
  climatology: '气候态',
  std: '标准差场',
  difference: '差值场',
}

export function SpatialFieldControls({ method, onMethod, onBaseline }: {
  method: SpatialFieldMethod
  onMethod: (method: SpatialFieldMethod) => void
  onBaseline: (range: [RangeBound, RangeBound]) => void
}) {
  const [start, setStart] = useState('')
  const [end, setEnd] = useState('')
  const [error, setError] = useState('')

  function applyBaseline(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const parsed = parseRangePair(start, end, '基准时段')
    if (parsed.value) {
      setError('')
      onBaseline(parsed.value)
    } else {
      setError(parsed.error ?? '请填写基准时段。')
    }
  }

  return (
    <div className={styles.fieldControls} role="group" aria-label="空间场计算">
      <label className={styles.fieldMethod}>
        <span>空间场类型</span>
        <select value={method} onChange={(event) => onMethod(event.target.value as SpatialFieldMethod)}>
          <option value="climatology">气候态（逐点均值）</option>
          <option value="std">标准差场（逐点标准差）</option>
          <option value="difference">{FIELD_LABELS.difference}</option>
        </select>
      </label>
      {method === 'difference' && (
        <form className={styles.baselineForm} aria-label="差值场基准时段" onSubmit={applyBaseline}>
          <label>
            <span>基准时段起始</span>
            <Input size="small" value={start} onChange={(event) => { setStart(event.target.value); setError('') }} />
          </label>
          <label>
            <span>基准时段结束</span>
            <Input size="small" value={end} onChange={(event) => { setEnd(event.target.value); setError('') }} />
          </label>
          <AppButton size="small" variant="primary" htmlType="submit">应用基准</AppButton>
          {error && <p className={styles.appearanceError} role="alert">{error}</p>}
        </form>
      )}
    </div>
  )
}
