import { describe, expect, it } from 'vitest'

import {
  emptyRoleMapping,
  inferDimensionMapping,
  planVariableResult,
  validateRoleMapping,
} from './dimensionMapping'

describe('dimension role inference', () => {
  it('matches common aliases case-insensitively in variable dimension order', () => {
    const result = inferDimensionMapping([
      'YEAR',
      'Latitude',
      'nav_lon',
    ])

    expect(result.mapping).toEqual({
      time: 'YEAR',
      lat: 'Latitude',
      lon: 'nav_lon',
    })
    expect(result.details.time.candidates).toEqual(['YEAR'])
    expect(result.details.lat.candidates).toEqual(['Latitude'])
    expect(result.hints).toEqual([])
  })

  it('covers the configured common climate dimension aliases', () => {
    const result = inferDimensionMapping([
      'valid_time',
      'yc',
      'xlon',
    ])
    expect(result.mapping).toEqual({
      time: 'valid_time',
      lat: 'yc',
      lon: 'xlon',
    })
  })

  it('prefers the canonical exact match when multiple candidates exist and gives a hint', () => {
    const result = inferDimensionMapping(['date', 'time', 'y', 'x'])

    expect(result.mapping.time).toBe('time')
    expect(result.details.time.status).toBe('resolved-multiple')
    expect(result.details.time.candidates).toEqual(['date', 'time'])
    expect(result.hints).toHaveLength(1)
    expect(result.hints[0]).toContain('date')
    expect(result.hints[0]).toContain('time')
    expect(result.hints[0]).toContain('精确匹配')
  })

  it('does not silently guess when multiple non-canonical candidates exist', () => {
    const result = inferDimensionMapping(['date', 'datetime', 'y', 'x'])

    expect(result.mapping.time).toBeNull()
    expect(result.details.time.status).toBe('ambiguous')
    expect(result.details.time.candidates).toEqual(['date', 'datetime'])
    expect(result.hints[0]).toContain('手动选择')
  })

  it('leaves unknown dimensions unmapped', () => {
    const result = inferDimensionMapping(['foo', 'bar'])

    expect(result.mapping).toEqual(emptyRoleMapping())
    expect(result.details.time.status).toBe('none')
  })
})

describe('role mapping validation', () => {
  it('accepts distinct dimensions belonging to the variable', () => {
    const result = validateRoleMapping(
      { time: 'time', lat: 'lat', lon: 'lon' },
      ['time', 'lat', 'lon'],
    )
    expect(result.errors).toEqual([])
  })

  it('reports duplicate and unknown dimensions', () => {
    const result = validateRoleMapping(
      { time: 'year', lat: 'year', lon: 'missing' },
      ['year', 'latitude', 'longitude'],
    )
    expect(result.duplicateDimensions).toEqual(['year'])
    expect(result.invalidDimensions).toEqual(['missing'])
    expect(result.errors.join(' ')).toContain('year')
    expect(result.errors.join(' ')).toContain('missing')
  })
})

describe('variable result planning', () => {
  const mapping = { time: 'year', lat: 'latitude', lon: 'longitude' }

  function plan(
    view: Parameters<typeof planVariableResult>[0],
    dimensions: string[],
    roles: ReturnType<typeof emptyRoleMapping>,
  ) {
    return planVariableResult(view, { dimensions, shape: dimensions.map(() => 2) }, roles)
  }

  it('requires the series view for both one-dimensional and singleton-expanded variables', () => {
    const timeOnly = { ...emptyRoleMapping(), time: 'year' }
    expect(plan('map', ['year'], timeOnly)).toMatchObject({
      kind: 'unavailable',
      title: '一维数据无法查看空间场',
    })
    expect(plan('chart', ['year'], timeOnly)).toMatchObject({ kind: 'variable', reduceDims: [] })

    const variable = { dimensions: ['year', 'mode'], shape: [9901, 1] }
    expect(planVariableResult('map', variable, timeOnly).kind).toBe('unavailable')
    expect(planVariableResult('chart', variable, timeOnly)).toEqual({
      kind: 'variable',
      reduceDims: [],
      singletonDims: ['mode'],
    })
  })

  it('uses a raw two-dimensional field and prefers time when reducing to a series', () => {
    const axes = ['year', 'latitude']
    const timeAndLat = { ...mapping, lon: null }
    expect(plan('map', axes, timeAndLat)).toMatchObject({ kind: 'variable', reduceDims: [] })
    expect(plan('chart', axes, timeAndLat)).toMatchObject({ kind: 'variable', reduceDims: ['latitude'] })
    expect(plan('chart', ['row', 'column'], emptyRoleMapping())).toMatchObject({
      kind: 'variable',
      reduceDims: ['row'],
    })
  })

  it('uses the dedicated climate and regional mean endpoints for time, latitude and longitude', () => {
    const axes = Object.values(mapping)
    expect(plan('map', axes, mapping).kind).toBe('spatial-field')
    expect(plan('chart', axes, mapping).kind).toBe('regional-mean')
  })

  it('reduces extra dimensions while keeping the relevant spatial or time axes', () => {
    const axes = ['level', ...Object.values(mapping)]
    expect(plan('map', axes, mapping)).toMatchObject({
      kind: 'spatial-field',
      reduceDims: ['level'],
    })
    expect(plan('chart', axes, mapping)).toMatchObject({
      kind: 'variable',
      reduceDims: ['level', 'latitude', 'longitude'],
    })
  })

  it('keeps temporal field choices for a one-sample time axis', () => {
    const variable = { dimensions: ['year', 'latitude', 'longitude'], shape: [1, 2, 2] }
    const inferred = inferDimensionMapping(['latitude', 'longitude'], ['year'])
    expect(inferred.mapping).toEqual(mapping)
    expect(planVariableResult('map', variable, inferred.mapping)).toEqual({ kind: 'spatial-field', reduceDims: [] })
  })

  it('prompts for missing axes and reports scalar variables', () => {
    const axes = ['a', 'b', 'c']
    const unmapped = emptyRoleMapping()
    expect(plan('map', axes, unmapped).kind).toBe('unavailable')
    expect(plan('chart', axes, unmapped).kind).toBe('unavailable')
    expect(plan('map', [], unmapped).kind).toBe('unavailable')
  })
})
