import { describe, expect, it } from 'vitest'

import {
  EMPTY_RANGE_FORM,
  buildSelectionRequest,
  parseBoundText,
} from './analysisSelection'

const DIMS = ['year', 'latitude', 'longitude']
const MAPPING = {
  time: 'year',
  lat: 'latitude',
  lon: 'longitude',
}

describe('analysis selection request builder', () => {
  it('parses numeric strings as numbers and keeps ISO date strings', () => {
    expect(parseBoundText(' 2000 ')).toBe(2000)
    expect(parseBoundText('-12.5')).toBe(-12.5)
    expect(parseBoundText('1e3')).toBe(1000)
    expect(parseBoundText('2000-01-01')).toBe('2000-01-01')
    expect(parseBoundText('   ')).toBeNull()
  })

  it('builds the shared SelectionRequest with normalized roles and ranges', () => {
    const result = buildSelectionRequest({
      variable: 'temperature',
      dimensions: DIMS,
      mapping: MAPPING,
      ranges: {
        ...EMPTY_RANGE_FORM,
        timeStart: '2000',
        timeEnd: '2002',
        latMin: '-10',
        latMax: '40',
        lonMin: '100',
        lonMax: '160',
      },
    })

    expect(result.errors).toEqual([])
    expect(result.selection).toEqual({
      variable: 'temperature',
      dimensions: MAPPING,
      time_range: [2000, 2002],
      spatial_range: { lat: [-10, 40], lon: [100, 160] },
    })
  })

  it('supports ISO time bounds and only includes provided spatial axes', () => {
    const result = buildSelectionRequest({
      variable: 'temperature',
      dimensions: DIMS,
      mapping: MAPPING,
      ranges: {
        ...EMPTY_RANGE_FORM,
        timeStart: '1980-01-01',
        timeEnd: '2010-12-31',
        lonMin: '100',
        lonMax: '160',
      },
    })

    expect(result.errors).toEqual([])
    expect(result.selection?.time_range).toEqual([
      '1980-01-01',
      '2010-12-31',
    ])
    expect(result.selection?.spatial_range).toEqual({ lon: [100, 160] })
  })

  it('rejects partial, mixed-type, non-numeric spatial and inverted ranges locally', () => {
    const partial = buildSelectionRequest({
      variable: 'temperature',
      dimensions: DIMS,
      mapping: MAPPING,
      ranges: { ...EMPTY_RANGE_FORM, timeStart: '2000' },
    })
    expect(partial.selection).toBeNull()
    expect(partial.errors[0]).toContain('时间范围需要同时填写')

    const mixed = buildSelectionRequest({
      variable: 'temperature',
      dimensions: DIMS,
      mapping: MAPPING,
      ranges: {
        ...EMPTY_RANGE_FORM,
        timeStart: '2000',
        timeEnd: '2001-01-01',
      },
    })
    expect(mixed.errors[0]).toContain('同一类型')

    const inverted = buildSelectionRequest({
      variable: 'temperature',
      dimensions: DIMS,
      mapping: MAPPING,
      ranges: { ...EMPTY_RANGE_FORM, latMin: '40', latMax: '-10' },
    })
    expect(inverted.errors[0]).toContain('起始值不能大于结束值')

    const nonNumeric = buildSelectionRequest({
      variable: 'temperature',
      dimensions: DIMS,
      mapping: MAPPING,
      ranges: {
        ...EMPTY_RANGE_FORM,
        latMin: '2000-01-01',
        latMax: '2001-01-01',
      },
    })
    expect(nonNumeric.errors[0]).toContain('必须填写数值')
  })

  it('requires a mapped role before using its range', () => {
    const result = buildSelectionRequest({
      variable: 'temperature',
      dimensions: DIMS,
      mapping: { time: null, lat: 'latitude', lon: 'longitude' },
      ranges: {
        ...EMPTY_RANGE_FORM,
        timeStart: '2000',
        timeEnd: '2001',
      },
    })
    expect(result.selection).toBeNull()
    expect(result.errors.join(' ')).toContain('time 选择实际维度')
  })

  it('reports duplicate role mappings and missing variable', () => {
    const duplicate = buildSelectionRequest({
      variable: 'temperature',
      dimensions: DIMS,
      mapping: { time: 'year', lat: 'year', lon: 'longitude' },
      ranges: EMPTY_RANGE_FORM,
    })
    expect(duplicate.selection).toBeNull()
    expect(duplicate.errors.join(' ')).toContain('不能同时映射')

    const missing = buildSelectionRequest({
      variable: null,
      dimensions: [],
      mapping: { time: null, lat: null, lon: null },
      ranges: EMPTY_RANGE_FORM,
    })
    expect(missing.selection).toBeNull()
    expect(missing.errors[0]).toContain('请先选择数据变量')
  })
})
