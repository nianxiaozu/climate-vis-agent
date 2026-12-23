import { describe, expect, it } from 'vitest'

import {
  buildLineOption,
  buildMatrixFieldOption,
  buildSpatialFieldOption,
  countFiniteMatrixValues,
  formatNumberValue,
  isGregorianIsoDate,
} from './chartOptions'

describe('chart options', () => {
  it('detects Gregorian ISO dates but not non-standard calendar dates', () => {
    expect(isGregorianIsoDate('2000-02-29')).toBe(true)
    expect(isGregorianIsoDate('2000-01-01T12:30:00')).toBe(true)
    expect(isGregorianIsoDate('2001-02-29')).toBe(false)
    expect(isGregorianIsoDate('2000-01-01 00:00:00')).toBe(true)
    expect(isGregorianIsoDate('not-a-date')).toBe(false)
  })

  it('formats numbers and null safely', () => {
    expect(formatNumberValue(12)).toBe('12')
    expect(formatNumberValue(1.23456, 2)).toBe('1.23')
    expect(formatNumberValue(null)).toBe('—')
  })

  it('builds a numeric line option with units, title and data pairs', () => {
    const option = buildLineOption({
      xValues: [2000, 2001, 2002],
      yValues: [1, null, 3],
      xName: 'year (time)',
      seriesName: 'temperature',
      title: 'Near-surface temperature',
      subtitle: '变量序列 · 单位: K',
      units: 'K',
    })
    const series = (option.series as Array<Record<string, unknown>>)[0]
    const xAxis = option.xAxis as Record<string, unknown>
    const yAxis = option.yAxis as Record<string, unknown>

    expect(option.animation).toBe(false)
    expect((option.title as Record<string, unknown>).text).toBe(
      'Near-surface temperature',
    )
    expect(xAxis.type).toBe('value')
    expect(xAxis.name).toBe('year (time)')
    expect(yAxis.name).toBe('temperature (K)')
    expect(series.type).toBe('line')
    expect(series.data).toEqual([
      [2000, 1],
      [2001, null],
      [2002, 3],
    ])
  })

  it('uses time axis for Gregorian ISO strings and category for other strings', () => {
    const iso = buildLineOption({
      xValues: ['2000-01-01T00:00:00', '2001-01-01T00:00:00'],
      yValues: [1, 2],
      xName: 'time',
      seriesName: 'tas',
      title: 'tas',
    })
    expect((iso.xAxis as Record<string, unknown>).type).toBe('time')

    const category = buildLineOption({
      xValues: ['2001-02-29', '2002-01-01'],
      yValues: [1, 2],
      xName: 'time',
      seriesName: 'tas',
      title: 'tas',
    })
    expect((category.xAxis as Record<string, unknown>).type).toBe('category')
    expect((category.xAxis as Record<string, unknown>).data).toEqual([
      '2001-02-29',
      '2002-01-01',
    ])
  })

  it('builds a lon/lat scatter field with continuous visualMap and skips null values', () => {
    const option = buildSpatialFieldOption({
      lon: [100, 110],
      lat: [10, 20],
      values: [
        [1, null],
        [3, 4],
      ],
      title: '气候态温度',
      subtitle: '气候态空间场 · 单位: K',
      units: 'K',
    })
    const series = (option.series as Array<Record<string, unknown>>)[0]
    const visualMap = option.visualMap as Record<string, unknown>
    const tooltip = option.tooltip as {
      formatter: (params: unknown) => string
    }

    expect(series.type).toBe('scatter')
    expect(series.data).toEqual([
      [100, 10, 1],
      [100, 20, 3],
      [110, 20, 4],
    ])
    expect(visualMap.min).toBe(1)
    expect(visualMap.max).toBe(4)
    expect(tooltip.formatter({ value: [100, 20, 3] })).toContain('3 K')
    expect((option.title as Record<string, unknown>).text).toBe('气候态温度')
  })

  it('builds a categorical heatmap for generic 2D variables', () => {
    const option = buildMatrixFieldOption({
      xValues: ['2000', '2001'],
      yValues: ['10', '20'],
      values: [
        [1, 2],
        [null, 4],
      ],
      xName: 'year',
      yName: 'latitude',
      title: '二维场',
      subtitle: '二维空间场',
      units: 'K',
    })
    const series = (option.series as Array<Record<string, unknown>>)[0]
    expect(series.type).toBe('heatmap')
    expect(series.data).toEqual([
      [0, 0, 1],
      [1, 0, 2],
      [1, 1, 4],
    ])
    expect(countFiniteMatrixValues([[1, null], [3, 4]])).toBe(3)
  })
})
