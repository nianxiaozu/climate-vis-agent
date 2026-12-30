import { Input } from 'antd'
import { useMemo, useState, type FormEvent, type ReactNode, type Ref } from 'react'

import { AppButton } from '../../../components/common/AppButton'
import { parseBoundText } from '../analysisSelection'
import { formatNumberValue } from '../chartOptions'
import {
  COLOR_MAPS, createColorScale, type ColorMap, type ColorRange, type ColorScale,
} from './colorScale'
import styles from './map.module.css'

const DEFAULT_DRAFT = { palette: 'Viridis' as ColorMap, levels: '16', min: '', max: '' }
const DEFAULT_APPLIED = { palette: DEFAULT_DRAFT.palette, levels: 16, min: null, max: null }
type Appearance = { palette: ColorMap; levels: number; min: number | null; max: number | null }

export function FieldAppearance({
  range,
  children,
  controls,
  settingsAbove = false,
}: {
  range: ColorRange | null
  children: (scale: ColorScale | null) => ReactNode
  controls?: ReactNode
  settingsAbove?: boolean
}) {
  const [draft, setDraft] = useState(DEFAULT_DRAFT)
  const [applied, setApplied] = useState<Appearance>(DEFAULT_APPLIED)
  const [error, setError] = useState('')
  const [lastRange, setLastRange] = useState<ColorRange | null>(null)
  if (range && (range.min !== lastRange?.min || range.max !== lastRange?.max)) {
    setLastRange(range)
  }
  const scale = useMemo(() => {
    if (!range) return null
    // 范围切片可能让自动端越过手动端。保留手动值，将自动端收在同一边界。
    const min = applied.min ?? Math.min(range.min, applied.max ?? range.max)
    const max = applied.max ?? Math.max(range.max, applied.min ?? range.min)
    return createColorScale({ min, max }, applied.palette, applied.levels)
  }, [applied, range])
  const plot = useMemo(() => children(scale), [children, scale])
  const visibleRange = range ?? lastRange

  function apply(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const levels = Number(draft.levels)
    const min = parseBoundText(draft.min)
    const max = parseBoundText(draft.max)
    const nextMin = min ?? range?.min
    const nextMax = max ?? range?.max
    if (!Number.isInteger(levels) || levels < 2 || levels > 64) {
      setError('色阶数须为 2 到 64 之间的整数。')
    } else if (typeof min === 'string' || typeof max === 'string') {
      setError('色标上下限须为有限数值。')
    } else if (
      (min !== null || max !== null) &&
      typeof nextMin === 'number' && typeof nextMax === 'number' && nextMin >= nextMax
    ) {
      setError('色标下限须小于上限。')
    } else {
      setApplied({ palette: draft.palette, levels, min, max })
      setError('')
    }
  }

  function reset() {
    setDraft(DEFAULT_DRAFT)
    setApplied(DEFAULT_APPLIED)
    setError('')
  }

  return (
    <>
      {!settingsAbove && plot}
      <div className={styles.appearancePanel}>
        <form className={styles.appearance} aria-label="空间场绘图设置" onSubmit={apply} noValidate>
          <label>
            <span>色标配色</span>
            <select
              value={draft.palette}
              onChange={(event) => setDraft({ ...draft, palette: event.target.value as ColorMap })}
            >
              {Object.keys(COLOR_MAPS).map((name) => <option key={name}>{name}</option>)}
            </select>
          </label>
          <label className={styles.levelInput}>
            <span>色阶数</span>
            <Input type="number" size="small" min={2} max={64} step={1} value={draft.levels}
              onChange={(event) => setDraft({ ...draft, levels: event.target.value })} />
          </label>
          <label>
            <span>色标下限</span>
            <Input size="small" value={draft.min} placeholder={visibleRange ? `自动 (${formatNumberValue(visibleRange.min)})` : '自动'}
              onChange={(event) => setDraft({ ...draft, min: event.target.value })} />
          </label>
          <label>
            <span>色标上限</span>
            <Input size="small" value={draft.max} placeholder={visibleRange ? `自动 (${formatNumberValue(visibleRange.max)})` : '自动'}
              onChange={(event) => setDraft({ ...draft, max: event.target.value })} />
          </label>
          <div className={styles.appearanceActions}>
            <AppButton size="small" variant="primary" htmlType="submit" autoInsertSpace={false}>应用</AppButton>
            <AppButton size="small" onClick={reset} autoInsertSpace={false}>重置</AppButton>
          </div>
          {error && <p role="alert" className={styles.appearanceError}>{error}</p>}
        </form>
        {controls}
      </div>
      {settingsAbove && plot}
    </>
  )
}

export function FieldColorbar({ scale, width, ref }: { scale: ColorScale; width?: number; ref?: Ref<HTMLDivElement> }) {
  const { min, max, colors } = scale
  const plotWidth = width ?? 0
  const divisions = plotWidth < 230 ? 1 : plotWidth < 470 ? 2 : 4
  const stops = min === max ? [0.5] : Array.from({ length: divisions + 1 }, (_, i) => i / divisions)
  return (
    <div ref={ref} className={width === undefined ? `${styles.scale} ${styles.chartScale}` : styles.scale} aria-label="色标">
      <div className={styles.bands} data-chart-outline>
        {colors.map((color, index) => <span key={index} data-chart-fill style={{ backgroundColor: color }} />)}
      </div>
      {stops.map((t) => (
        <span className={styles.level} data-chart-text key={t} style={{ left: `${t * 100}%` }}>
          {formatNumberValue(min * (1 - t) + max * t)}
        </span>
      ))}
    </div>
  )
}
