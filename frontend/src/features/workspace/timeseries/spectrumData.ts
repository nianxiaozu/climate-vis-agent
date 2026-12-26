import type { JsonValue, PowerSpectrumResponse } from '../../../api/types'
import { asNumericVector } from '../variableData'

export const SPECTRUM_LEVELS = [
  { level: '90', color: '#ef8989' }, { level: '95', color: '#dc4444' }, { level: '99', color: '#991b1b' },
] as const

type ThresholdCurve = (typeof SPECTRUM_LEVELS)[number] & { values: (number | null)[] }

interface SpectrumPeak {
  period: number
  power: number
  level: ThresholdCurve['level']
  threshold: number
}

function significantPeaks(
  periods: number[], power: (number | null)[], curves: ThresholdCurve[], [min, max]: [number, number],
) {
  const candidates: SpectrumPeak[] = []
  // 需要两侧都有较低的实测功率。平顶峰只取中间一个采样点。
  for (let start = 1; start < power.length - 1; start++) {
    const height = power[start]
    const left = power[start - 1]
    if (height === null || left === null || height <= left) continue
    let end = start
    while (end + 1 < power.length && power[end + 1] === height) end++
    const right = power[end + 1]
    const index = Math.floor((start + end) / 2)
    start = end
    if (right == null || height <= right) continue
    const period = periods[index]
    if (period < min || period > max) continue
    for (let i = curves.length - 1; i >= 0; i--) {
      const threshold = curves[i].values[index]
      if (threshold != null && height >= threshold) {
        candidates.push({ period, power: height, level: curves[i].level, threshold })
        break
      }
    }
  }

  const spacing = (max - min) / 10
  // 周期由频率取倒数，避免舍入后把恰好等于最小间隔的点误判为更远。
  const tolerance = 2 * Number.EPSILON * max
  const selected: SpectrumPeak[] = []
  candidates.sort((a, b) => b.power - a.power || a.period - b.period)
  for (const peak of candidates) {
    if (selected.every(other => Math.abs(peak.period - other.period) > spacing + tolerance)) {
      selected.push(peak)
    }
    if (selected.length === 9) break
  }
  return selected.sort((a, b) => a.period - b.period)
}

export function spectrumAtPosition(
  result: PowerSpectrumResponse, positions: ReadonlyMap<string, number>, periodRange: [number, number] | null,
) {
  const dimensions = result.dims.slice(0, -1)
  // 接口按频率递增返回所有曲线，换算成周期后同步反转各列。
  function inPeriodOrder(field: JsonValue) {
    const values = dimensions.reduce((data, dim) =>
      Array.isArray(data) ? data[positions.get(dim) ?? 0] ?? [] : [], field)
    return asNumericVector(values).reverse()
  }
  const power = inPeriodOrder(result.power)
  if (!power.some(value => value !== null)) return null
  const periods = result.freq.map(freq => 1 / freq).reverse()
  const thresholds = SPECTRUM_LEVELS.map(curve => ({ ...curve, values: inPeriodOrder(result.thresholds[curve.level]) }))
  const range = periodRange ?? [periods[0], periods[periods.length - 1]]
  return { periods, power, thresholds, range, peaks: significantPeaks(periods, power, thresholds, range) }
}

export type SpectrumData = NonNullable<ReturnType<typeof spectrumAtPosition>>
