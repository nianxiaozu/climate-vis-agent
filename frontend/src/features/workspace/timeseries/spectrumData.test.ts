import { describe, expect, it } from 'vitest'

import type { PowerSpectrumResponse, WaveletResponse } from '../../../api/types'
import { globalWaveletSpectrum, spectrumAtPosition } from './spectrumData'

function response(periods: number[], power: (number | null)[]): PowerSpectrumResponse {
  return {
    variable: 'signal', time_unit: 'year', sampling_interval: 1, sample_count: 256,
    cache_hit: false, cache_key: 'spectrum', method: 'periodogram', mctest: false, hifac: 1,
    dims: ['freq'], coordinates: {}, freq: periods.map(period => 1 / period).reverse(), power: [...power].reverse(),
    thresholds: { '90': periods.map(() => 3), '95': periods.map(() => 5), '99': periods.map(() => 8) },
    significance: null, significance_level: null,
  }
}

describe('significant spectrum peaks', () => {
  it('keeps the nine strongest qualifying peaks and numbers them in period order', () => {
    const periods = Array.from({ length: 102 }, (_, i) => i + 1)
    const centers = Array.from({ length: 10 }, (_, i) => 2 + 11 * i)
    const power = periods.map(period => centers.includes(period) ? 10 + period : 0)
    const data = spectrumAtPosition(response(periods, power), new Map(), null)!
    expect(data.peaks.map(peak => peak.power)).toEqual(centers.slice(1).map(period => 10 + period))
    for (const [i, peak] of data.peaks.entries()) {
      for (const other of data.peaks.slice(i + 1)) expect(other.period - peak.period).toBeGreaterThan((102 - 1) / 10)
    }
  })

  it('takes spacing from the requested range and rejects even exactly one tenth apart', () => {
    const periods = [5, 8, 12, 16, 18, 20, 24, 32, 36, 40, 50]
    const result = response(periods, [0, 5, 0, 10, 0, 7, 0, 8, 0, 6, 0])
    expect(spectrumAtPosition(result, new Map(), [1, 81])?.peaks.map(peak => peak.period)).toEqual([16, 32])
    expect(spectrumAtPosition(result, new Map(), [25, 35])?.peaks.map(peak => peak.period)).toEqual([32])
    const decimal = response([1, 1.2, 1.8, 2.2, 3], [0, 8, 0, 5, 0])
    expect(spectrumAtPosition(decimal, new Map(), [1, 11])?.peaks).toHaveLength(1)
  })

  it('counts a plateau once and excludes subthreshold peaks, missing neighbors and band edges', () => {
    const power = [20, 0, 2, 0, 5, 5, 5, 0, null, 10, 0, 21]
    const periods = power.map((_, i) => i + 1)
    const data = spectrumAtPosition(response(periods, power), new Map(), null)!
    expect(data.peaks).toEqual([{ period: 6, power: 5, level: '95', threshold: 5 }])
  })

  it('caps global wavelet peaks at nine and uses the selected range for spacing and inclusion', () => {
    const period = Array.from({ length: 120 }, (_, index) => index + 1)
    const centers = Array.from({ length: 11 }, (_, index) => 2 + 11 * index)
    const globalPower = period.map((value) => centers.includes(value) ? 10 + value : value === 31 ? 20 : 0)
    const result: WaveletResponse = {
      variable: 'signal', time_unit: 'year', sampling_interval: 1, sample_count: 3,
      cache_hit: false, cache_key: 'wavelet', mother: 'morlet', significance_level: 0.99, lag1: 0,
      time: [0, 1, 2], coi: [0, 30, 0], period,
      power: globalPower.map((value) => [0, 3 * value, 0]), significance: period.map(() => [0, 0, 0]),
      global_ws: globalPower, global_signif: period.map(() => 10),
    }
    const peaks = globalWaveletSpectrum(result, [1, 102])!.peaks
    expect(peaks.map(({ period }) => period)).toEqual(centers.slice(1, 10))
    expect(peaks.every((peak, index) => peaks.slice(index + 1).every((other) => other.period - peak.period > 10.1))).toBe(true)
    expect(globalWaveletSpectrum(result, [28, 36])?.peaks.map(({ period }) => period)).toEqual([31, 35])
  })
})
