import type { PreprocessOperation, RoleKey, VariableMetadata } from '../../../api/types'
import { isNumericDtype } from '../variableData'

export const OPERATORS = {
  detrend: '去趋势', standardize: '标准化', deseasonalize: '去季节循环',
  filter: '滤波', smooth: '滑动平均', interp: '缺测值插值',
  std_field: '沿维度标准差', anomaly: '距平',
  weighted_mean: '面积加权平均', weighted_std: '面积加权标准差',
  regrid: '网格插值', spatial_smooth: '空间平滑', mask: '矩形掩膜',
}
export type Operator = keyof typeof OPERATORS
export const operatorNames = Object.keys(OPERATORS) as Operator[]

export interface Step {
  id: number
  op: Operator
  values: Record<string, string>
}

type Mapping = Record<RoleKey, string | null>
interface Axis {
  name: string
  size: number | null
  coordinate: 'numeric' | 'datetime' | 'index' | 'other'
}
export interface InputShape {
  axes: Axis[]
  numeric: boolean
  mapping: Mapping
}

export type RegridTarget = { lat: number[]; lon: number[] } | { error: string; retryable?: boolean }

export function inputShape(variable: VariableMetadata, coordinates: VariableMetadata[], mapping: Mapping): InputShape {
  const axes = variable.dimensions.map((name, index): Axis => {
    const coord = coordinates.find((c) => c.name === name && c.dimensions.length === 1 && c.dimensions[0] === name)
    // 非标准日历的 CFTimeIndex 在元数据中以 object 表示。
    const isDate = coord?.dtype.startsWith('datetime64') || (coord?.dtype === 'object' && name === mapping.time)
    return {
      name, size: variable.shape[index],
      coordinate: !coord ? 'index' : isNumericDtype(coord.dtype) ? 'numeric' : isDate ? 'datetime' : 'other',
    }
  })
  return { axes, numeric: isNumericDtype(variable.dtype), mapping }
}

const spatialOps = new Set<Operator>(['weighted_mean', 'weighted_std', 'regrid', 'spatial_smooth', 'mask'])
export const isSpatial = (op: Operator) => spatialOps.has(op)

function eligibleAxes(op: Operator, input: InputShape) {
  return input.axes.filter(({ size, coordinate }) => {
    if (size !== null && size <= 1) return false
    if (op === 'deseasonalize') return coordinate === 'datetime'
    if (op === 'filter') return size === null || size >= 3
    if (op === 'interp' || op === 'detrend') return coordinate !== 'other'
    return true
  })
}

export function isAvailable(op: Operator, input: InputShape) {
  if (!input.numeric && op !== 'mask') return false
  if (!isSpatial(op)) return eligibleAxes(op, input).length > 0
  const { lat, lon } = input.mapping
  const y = input.axes.find((a) => a.name === lat && (a.size === null || a.size > 1))
  const x = input.axes.find((a) => a.name === lon && (a.size === null || a.size > 1))
  if (!x || !y || x === y) return false
  if (op === 'spatial_smooth') return true
  if (op === 'weighted_mean' || op === 'weighted_std') return y.coordinate === 'numeric'
  if (op === 'mask') {
    return [x, y].every((axis) => axis.coordinate === 'numeric' || axis.coordinate === 'index')
  }
  return y.coordinate === 'numeric' && x.coordinate === 'numeric'
}

export function newStep(id: number, op: Operator, input: InputShape): Step {
  const axes = eligibleAxes(op, input)
  const preferred = axes.find((a) => a.name === input.mapping.time) ?? axes[0]
  const step: Step = { id, op, values: !isSpatial(op) && preferred ? { dim: preferred.name } : {} }
  for (const field of fieldsFor(step, input)) step.values[field.key] ??= field.initial
  return step
}

type Options = Record<string, string>
interface FieldBase { key: string; label: string; initial: string }
export type Field = FieldBase & (
  | { kind: 'select'; options: Options }
  | { kind: 'number'; min?: number; max?: number; integer?: boolean; optional?: boolean; placeholder?: string }
)
function select(key: string, label: string, initial: string, options: Options): Field {
  return { kind: 'select', key, label, initial, options }
}
function number(key: string, label: string, initial: number, min?: number, max?: number, integer = false): Field {
  return { kind: 'number', key, label, initial: String(initial), min, max, integer }
}
function parameterFields({ op, values }: Step, size: number | null): Field[] {
  const maxOrder = size === null ? undefined : size - 1
  switch (op) {
    case 'detrend': return [number('order', '多项式阶数', 1, 0, maxOrder, true)]
    case 'standardize': {
      const method = values.method ?? 'zscore'
      const fields = [select('method', '标准化方法', method, {
        zscore: 'Z-score', minmax: '最小–最大', robust: '稳健标准化', mean: '均值标准化',
      })]
      if (method === 'zscore') fields.push(number('ddof', '自由度修正', 1, 0, maxOrder, true))
      if (method === 'minmax') fields.push(number('rangeLow', '输出下限', 0), number('rangeHigh', '输出上限', 1))
      if (method === 'robust') fields.push(number('q_low', '下分位数', 0.25, 0, 1), number('q_high', '上分位数', 0.75, 0, 1))
      return fields
    }
    case 'deseasonalize':
      return [select('cycle', '分组周期', 'month', { month: '月', season: '季节', dayofyear: '年内日', hour: '小时' })]
    case 'filter': {
      const method = values.method ?? (size !== null && size < 13 ? 'lanczos' : 'butter')
      const fields = [
        select('method', '滤波方法', method, { butter: 'Butterworth', lanczos: 'Lanczos' }),
        select('pass_type', '通带', 'low', { low: '低通', high: '高通', band: '带通' }),
      ]
      if (values.pass_type === 'band') fields.push(number('shortPeriod', '短截止周期', 6), number('longPeriod', '长截止周期', 12))
      else fields.push(number('period', '截止周期', 6))
      if (method === 'butter') fields.push(number('sampling_frequency', '采样频率', 1), number('order', '滤波阶数', 3, 1, undefined, true))
      else {
        const windowLimit = Math.min(21, size ?? 21)
        const window = windowLimit % 2 ? windowLimit : windowLimit - 1
        fields.push(number('window_length', '窗口长度（奇数）', window, 3, size ?? undefined, true))
      }
      return fields
    }
    case 'smooth': return [
      number('window', '窗口长度', Math.min(3, size ?? 3), 1, size ?? undefined, true),
      select('center', '窗口对齐', 'true', { true: '居中', false: '右端' }),
    ]
    case 'interp': return [select('method', '插值方法', 'linear', { linear: '线性', nearest: '最近邻', cubic: '三次', quadratic: '二次' })]
    case 'regrid': return [
      select('method', '网格插值方法', 'linear', { linear: '线性', nearest: '最近邻', cubic: '三次', conservative: '保守' }),
    ]
    case 'spatial_smooth': {
      const method = values.method ?? 'gaussian'
      const fields = [select('method', '平滑方法', method, { gaussian: '高斯', rectangular: '矩形窗口', '5or9': '五点 / 九点' })]
      if (method === '5or9') fields.push(select('points', '平滑点数', '5', { '5': '五点', '9': '九点' }))
      else fields.push(number('n', method === 'gaussian' ? '平滑强度' : '窗口长度（奇数）', 3, 1, undefined, true))
      if (method !== 'gaussian') fields.push(number('times', '平滑次数', 1, 1, undefined, true))
      return fields
    }
    case 'mask': return [
      number('lat1', '纬度 1', -90, -90, 90), number('lat2', '纬度 2', 90, -90, 90),
      number('lon1', '经度 1', -180), number('lon2', '经度 2', 180),
    ]
    default: return []
  }
}

export function fieldsFor(step: Step, input: InputShape): Field[] {
  if (isSpatial(step.op)) return parameterFields(step, 0)
  const axes = eligibleAxes(step.op, input)
  const axis = axes.find((a) => a.name === step.values.dim)
  const options = Object.fromEntries(axes.map(({ name, size }) => [name, size === null ? name : `${name} (${size})`]))
  const fields = [select('dim', '计算维度', '', options), ...parameterFields(step, axis ? axis.size : 0)]
  if (step.op === 'interp' && axis?.coordinate === 'numeric') {
    fields.push({
      kind: 'number', key: 'coordinate_step', label: axis.name === input.mapping.time ? '时间步长（选填）' : '坐标步长（选填）',
      initial: '', optional: true, placeholder: '按步长补齐缺失坐标',
    })
  }
  return fields
}

function readOperation(step: Step, fields: Field[], input: InputShape, target?: RegridTarget): PreprocessOperation {
  if (!isAvailable(step.op, input)) throw new Error('当前步骤的输入维度或数据类型不适用，请调整顺序或移除此步。')
  const params: PreprocessOperation['params'] = {}
  if (isSpatial(step.op)) Object.assign(params, { lat_dim: input.mapping.lat, lon_dim: input.mapping.lon })
  for (const field of fields) {
    const value = step.values[field.key] ?? field.initial
    if (field.kind === 'select') {
      if (!Object.hasOwn(field.options, value)) throw new Error(`请重新选择${field.label}。`)
      params[field.key] = value
      continue
    }
    if (field.optional && !value.trim()) continue
    const number = value.trim() ? Number(value) : NaN
    if (!Number.isFinite(number)) throw new Error(`请填写有效的${field.label}。`)
    if ((field.min !== undefined && number < field.min) || (field.max !== undefined && number > field.max)) {
      throw new Error(`${field.label}超出范围（${field.min ?? '−∞'} 至 ${field.max ?? '+∞'}）。`)
    }
    if (field.integer && !Number.isInteger(number)) throw new Error(`${field.label}须为整数。`)
    params[field.key] = number
  }
  if (typeof params.coordinate_step === 'number' && params.coordinate_step <= 0) {
    throw new Error('补齐坐标的步长须大于 0。')
  }

  function ascendingPair(low: string, high: string, target: string, message: string) {
    const a = Number(params[low]), b = Number(params[high])
    if (a >= b) throw new Error(message)
    params[target] = [a, b]
    delete params[low]
    delete params[high]
  }
  if (params.method === 'minmax') ascendingPair('rangeLow', 'rangeHigh', 'feature_range', '输出下限须小于上限。')
  if (params.method === 'robust' && Number(params.q_low) >= Number(params.q_high)) throw new Error('下分位数须小于上分位数。')
  if (step.op === 'filter') {
    if (params.pass_type === 'band') ascendingPair('shortPeriod', 'longPeriod', 'period', '短截止周期须小于长截止周期。')
    const shortest = Number(Array.isArray(params.period) ? params.period[0] : params.period)
    const frequency = Number(params.sampling_frequency ?? 1)
    if (frequency <= 0 || shortest <= 2 / frequency) {
      throw new Error('截止周期须大于两个采样间隔，采样频率须为正。')
    }
    if (params.method === 'lanczos' && Number(params.window_length) % 2 === 0) throw new Error('Lanczos 窗口长度须为奇数。')
    if (params.method === 'butter') {
      const poles = Number(params.order) * (params.pass_type === 'band' ? 2 : 1)
      const required = 3 * (poles + 1) + 1
      const axis = input.axes.find((a) => a.name === params.dim)!
      if (axis.size !== null && axis.size < required) throw new Error(`该阶数的 Butterworth 滤波至少需要 ${required} 个样本。`)
    }
  }
  if (params.method === 'rectangular' && Number(params.n) % 2 === 0) throw new Error('矩形窗口长度须为奇数。')
  if (step.op === 'regrid') {
    if (!target) throw new Error('请选择目标数据集及其经纬度维度。')
    if ('error' in target) throw new Error(target.error)
    const { lat, lon } = target
    if (!lat.length || !lat.every((value) => Number.isFinite(value) && value >= -90 && value <= 90)) {
      throw new Error('目标纬度须为 −90° 至 90° 的有效坐标。')
    }
    if (!lon.length || !lon.every(Number.isFinite)) throw new Error('目标经度须为有效的数值坐标。')
    if ([lat, lon].some((axis) => new Set(axis).size !== axis.length)) throw new Error('目标经纬度不能有重复坐标。')
    if (params.method === 'conservative' && (lat.length < 2 || lon.length < 2)) {
      throw new Error('保守网格插值的目标经纬度各需要至少两个坐标。')
    }
    Object.assign(params, { target_lat: lat, target_lon: lon })
  }
  if (step.op === 'smooth') params.center = params.center === 'true'
  if (params.points !== undefined) {
    params.n = Number(params.points)
    delete params.points
  }
  return { op: step.op, params }
}

function outputShape(input: InputShape, { op, params }: PreprocessOperation): InputShape {
  let axes = input.axes
  if (op === 'weighted_mean' || op === 'weighted_std') {
    axes = axes.filter((a) => a.name !== params.lat_dim && a.name !== params.lon_dim)
  } else if (op === 'std_field') {
    axes = axes.filter((a) => a.name !== params.dim)
  } else if (op === 'regrid') {
    axes = axes.map((a) => {
      const target = a.name === params.lat_dim ? params.target_lat : a.name === params.lon_dim ? params.target_lon : null
      return Array.isArray(target) ? { ...a, size: target.length } : a
    })
  } else if (op === 'interp' && params.coordinate_step !== undefined) {
    axes = axes.map((a) => a.name === params.dim ? { ...a, size: null } : a)
  }
  return { ...input, axes }
}

export function planPipeline(steps: Step[], source: InputShape, targets?: ReadonlyMap<number, RegridTarget>) {
  let current = source
  const operations: PreprocessOperation[] = []
  const cards = steps.map((step) => {
    const input = current
    const fields = fieldsFor(step, input)
    let error = ''
    try {
      const operation = readOperation(step, fields, input, targets?.get(step.id))
      current = outputShape(input, operation)
      operations.push(operation)
    } catch (caught) {
      if (!(caught instanceof Error)) throw caught
      error = caught.message
    }
    return { step, fields, input, error }
  })
  return { cards, output: current, operations: operations.length === steps.length ? operations : null }
}
