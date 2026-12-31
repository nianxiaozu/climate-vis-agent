import { describe, expect, it } from 'vitest'

import type { VariableMetadata } from '../../../api/types'
import { inputShape, isAvailable, newStep, operatorNames, planPipeline, type Operator, type RegridTarget } from './pipeline'

const mapping = { time: 'date', lat: 'y', lon: 'x' }
const variable: VariableMetadata = {
  name: 'tas', dimensions: ['date', 'y', 'x'], shape: [120, 4, 5], dtype: 'float32', attributes: {},
}
const coords = variable.dimensions.map((name, i) => ({
  name, dimensions: [name], shape: [variable.shape[i]], dtype: i === 0 ? 'datetime64[ns]' : 'float64', attributes: {},
}))
const source = inputShape(variable, coords, mapping)
function draft(op: Operator, values: Record<string, string> = {}) {
  const step = newStep(1, op, source)
  return { ...step, values: { ...step.values, ...values } }
}
function params(op: Operator, values: Record<string, string> = {}) {
  return planPipeline([draft(op, values)], source).operations?.[0].params
}

function regrid(target?: RegridTarget, method = 'linear') {
  const step = draft('regrid', { method })
  return planPipeline([step], source, target && new Map([[step.id, target]]))
}

describe('preprocessing pipeline', () => {
  it('uses real axes, coordinate types and variable dtype to offer backend operators', () => {
    expect(operatorNames.filter((op) => isAvailable(op, source))).toHaveLength(13)
    const series = inputShape({ ...variable, shape: [120, 1, 1] }, [], mapping)
    expect(isAvailable('filter', series)).toBe(true)
    expect(isAvailable('regrid', series)).toBe(false)
    expect(isAvailable('deseasonalize', series)).toBe(false)
    const strings = inputShape({ ...variable, dtype: 'object' }, coords, mapping)
    expect(operatorNames.filter((op) => isAvailable(op, strings))).toEqual(['mask'])
    expect(isAvailable('deseasonalize', inputShape(variable, [{ ...coords[0], dtype: 'object' }], mapping))).toBe(true)
  })

  it.each([
    ['zscore', { ddof: 1 }], ['minmax', { feature_range: [-1, 2] }],
    ['robust', { q_low: 0.2, q_high: 0.8 }], ['mean', {}],
  ] as const)('only submits parameters used by %s', (method, expected) => {
    expect(params('standardize', { method, rangeLow: '-1', rangeHigh: '2', q_low: '0.2', q_high: '0.8' }))
      .toEqual({ dim: 'date', method, ...expected })
  })

  it('changes filter parameters with the method and pass type', () => {
    expect(params('filter')).toEqual({ dim: 'date', method: 'butter', pass_type: 'low', sampling_frequency: 1, order: 3, period: 6 })
    expect(params('filter', { method: 'lanczos', pass_type: 'band', shortPeriod: '4', longPeriod: '9' }))
      .toEqual({ dim: 'date', method: 'lanczos', pass_type: 'band', window_length: 21, period: [4, 9] })
    expect(params('filter', { pass_type: 'high', period: '3', sampling_frequency: '2' })?.period).toBe(3)
  })

  it('keeps booleans and smoothing options typed', () => {
    expect(params('spatial_smooth', { method: '5or9', points: '9', times: '2' }))
      .toEqual({ method: '5or9', n: 9, times: 2, lat_dim: 'y', lon_dim: 'x' })
    expect(params('spatial_smooth', { times: '2' })).not.toHaveProperty('times')
    expect(params('smooth', { center: 'false' })?.center).toBe(false)
  })

  it('only requests coordinate completion for a numeric axis with a positive step', () => {
    expect(params('interp', { dim: 'y' })).toEqual({ dim: 'y', method: 'linear' })
    const complete = draft('interp', { dim: 'y', coordinate_step: '0.5' })
    const smooth = draft('smooth', { dim: 'y', window: '5' })
    const plan = planPipeline([complete, smooth], source)
    expect(plan.operations?.map(({ params }) => params)).toEqual([
      { dim: 'y', method: 'linear', coordinate_step: 0.5 },
      { dim: 'y', window: 5, center: true },
    ])
    expect(plan.output.axes.find(({ name }) => name === 'y')?.size).toBeNull()
    expect(params('interp', { dim: 'date', coordinate_step: '0.5' })).toEqual({ dim: 'date', method: 'linear' })
    expect(params('interp', { dim: 'y', coordinate_step: '0' })).toBeUndefined()
  })

  it.each<[Operator, Record<string, string>]>([
    ['filter', { pass_type: 'band', shortPeriod: '10', longPeriod: '4' }],
    ['filter', { method: 'lanczos', window_length: '4' }],
    ['standardize', { method: 'robust', q_high: '0.1' }],
    ['smooth', { window: '' }],
  ])('blocks invalid parameters for %s', (op, values) => {
    const plan = planPipeline([draft(op, values)], source)
    expect(plan.operations).toBeNull()
    expect(plan.cards[0].error).toBeTruthy()
  })

  it('updates subsequent candidates and detects invalid axes after reordering', () => {
    const removeSpace = draft('weighted_mean')
    const alongLon = draft('smooth', { dim: 'x' })
    const valid = planPipeline([alongLon, removeSpace], source)
    expect(valid.operations?.map(({ op }) => op)).toEqual(['smooth', 'weighted_mean'])
    expect(valid.output.axes.map((axis) => axis.name)).toEqual(['date'])
    expect(isAvailable('weighted_std', valid.output)).toBe(false)
    const invalid = planPipeline([removeSpace, alongLon], source)
    expect(invalid.operations).toBeNull()
    expect(invalid.cards[1].error).toContain('维度')
    expect(planPipeline([removeSpace, draft('std_field')], source).output.axes).toEqual([])
  })

  it('submits resolved target coordinates in their original order and updates the output shape', () => {
    expect(regrid({ lat: [20, 10], lon: [-20, 0, 20] }).operations?.[0].params).toEqual({
      lat_dim: 'y', lon_dim: 'x', method: 'linear', target_lat: [20, 10], target_lon: [-20, 0, 20],
    })
    const { output } = regrid({ lat: [10], lon: [0, 20] })
    expect(output.axes.map((a) => a.size)).toEqual([120, 1, 2])
    expect(isAvailable('weighted_mean', output)).toBe(false)
  })

  it('requires a resolved grid with valid coordinates for the chosen method', () => {
    expect(regrid().operations).toBeNull()
    expect(regrid({ lat: [91], lon: [0] }).cards[0].error).toContain('目标纬度')
    expect(regrid({ lat: [10, 10], lon: [0] }).cards[0].error).toContain('重复坐标')
    expect(regrid({ lat: [10], lon: [0, 20] }, 'conservative').cards[0].error).toContain('至少两个坐标')
  })
})
