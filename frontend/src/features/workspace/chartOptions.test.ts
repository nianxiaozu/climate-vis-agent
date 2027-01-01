import { describe, expect, it } from 'vitest'

import {
  buildLineOption,
  buildMatrixFieldOption,
  formatNumberValue,
  isGregorianIsoDate,
} from './chartOptions'
import { createColorScale } from './map/colorScale'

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
    expect(formatNumberValue(0)).toBe('0')
    expect(formatNumberValue(1.0245e-8)).toBe('1.0245e-8')
    expect(formatNumberValue(1.01e-8, 5)).toBe('1.01e-8')
    expect(formatNumberValue(1e-8)).toBe('1e-8')
    expect(formatNumberValue(-7.55e-11, 2)).toBe('-7.55e-11')
    expect(formatNumberValue(null)).toBe('—')
  })

  it('builds a numeric line option with units and data pairs, leaving the title to the header', () => {
    const option = buildLineOption({
      xValues: [2000, 2001, 2002],
      yValues: [1, null, 3],
      xName: 'year (time)',
      seriesName: 'temperature',
      units: 'K',
    })
    const series = (option.series as Array<Record<string, unknown>>)[0]
    const xAxis = option.xAxis as Record<string, unknown>
    const yAxis = option.yAxis as Record<string, unknown>

    expect(option.animation).toBe(false)
    expect(option.title).toBeUndefined()
    expect(xAxis.type).toBe('value')
    expect(xAxis.name).toBe('year (time)')
    expect((xAxis.axisLabel as { formatter: (value: number) => string }).formatter(2000)).toBe('2000')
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
    })
    expect((iso.xAxis as Record<string, unknown>).type).toBe('time')

    const category = buildLineOption({
      xValues: ['2001-02-29', '2002-01-01'],
      yValues: [1, 2],
      xName: 'time',
      seriesName: 'tas',
    })
    expect((category.xAxis as Record<string, unknown>).type).toBe('category')
    expect((category.xAxis as Record<string, unknown>).data).toEqual([
      '2001-02-29',
      '2002-01-01',
    ])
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
      units: 'K',
      scale: createColorScale({ min: 1, max: 4 }, 'Plasma', 3),
    })
    const series = (option.series as Array<Record<string, unknown>>)[0]
    expect(series.type).toBe('heatmap')
    expect(series.data).toEqual([
      [0, 0, 1],
      [1, 0, 2],
      [1, 1, 4],
    ])
    expect(option.visualMap).toMatchObject({
      type: 'piecewise',
      pieces: [{ lt: 2 }, { gte: 2, lt: 3 }, { gte: 3 }],
    })
  })
})
