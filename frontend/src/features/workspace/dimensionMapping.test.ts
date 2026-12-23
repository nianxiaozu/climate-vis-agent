import { describe, expect, it } from 'vitest'

import {
  determineVariableBranch,
  emptyRoleMapping,
  inferDimensionMapping,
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

describe('variable branch determination', () => {
  it('routes 1D variables to the chart branch without a map', () => {
    const branch = determineVariableBranch(['year'], {
      time: 'year',
      lat: null,
      lon: null,
    })
    expect(branch.kind).toBe('series')
    expect(branch.canRenderChart).toBe(true)
    expect(branch.canRenderMap).toBe(false)
  })

  it('routes 2D variables to the analysis branch', () => {
    const branch = determineVariableBranch(['year', 'latitude'], {
      time: 'year',
      lat: 'latitude',
      lon: null,
    })
    expect(branch.kind).toBe('field-2d')
    expect(branch.canRenderAnalysis).toBe(true)
    expect(branch.canRenderMap).toBe(false)
  })

  it('enables map and chart for a 3D variable with a complete distinct mapping', () => {
    const branch = determineVariableBranch(
      ['year', 'latitude', 'longitude'],
      { time: 'year', lat: 'latitude', lon: 'longitude' },
    )
    expect(branch.kind).toBe('spatial-3d')
    expect(branch.canRenderMap).toBe(true)
    expect(branch.canRenderChart).toBe(true)
    expect(branch.message).toBeNull()
  })

  it('requires manual mapping when a 3D variable is missing roles', () => {
    const branch = determineVariableBranch(
      ['year', 'latitude', 'longitude'],
      { time: null, lat: 'latitude', lon: 'longitude' },
    )
    expect(branch.kind).toBe('mapping-required')
    expect(branch.missingRoles).toEqual(['time'])
    expect(branch.canRenderMap).toBe(false)
    expect(branch.canRenderChart).toBe(false)
  })

  it('rejects duplicate mappings on a 3D variable', () => {
    const branch = determineVariableBranch(
      ['year', 'latitude', 'longitude'],
      { time: 'year', lat: 'year', lon: 'longitude' },
    )
    expect(branch.kind).toBe('mapping-required')
    expect(branch.message).toContain('不能同时映射')
  })

  it('rejects variables with more than three dimensions or scalar variables', () => {
    expect(
      determineVariableBranch(
        ['year', 'lat', 'lon', 'depth'],
        { time: 'year', lat: 'lat', lon: 'lon' },
      ).kind,
    ).toBe('unsupported')
    expect(determineVariableBranch([], emptyRoleMapping()).kind).toBe(
      'unsupported',
    )
  })
})
