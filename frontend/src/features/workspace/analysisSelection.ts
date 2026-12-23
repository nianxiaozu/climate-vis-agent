import type {
  RangeBound,
  RoleKey,
  SelectionRequest,
} from '../../api/types'
import { validateRoleMapping } from './dimensionMapping'

export interface RangeFormValues {
  timeStart: string
  timeEnd: string
  latMin: string
  latMax: string
  lonMin: string
  lonMax: string
}

export const EMPTY_RANGE_FORM: RangeFormValues = {
  timeStart: '',
  timeEnd: '',
  latMin: '',
  latMax: '',
  lonMin: '',
  lonMax: '',
}

export function isRangeFormEmpty(ranges: RangeFormValues): boolean {
  return (
    !ranges.timeStart.trim() &&
    !ranges.timeEnd.trim() &&
    !ranges.latMin.trim() &&
    !ranges.latMax.trim() &&
    !ranges.lonMin.trim() &&
    !ranges.lonMax.trim()
  )
}

/** 数字字符串转为 number；其他非空字符串（如 ISO 日期）原样保留。 */
export function parseBoundText(text: string): RangeBound | null {
  const trimmed = text.trim()
  if (!trimmed) {
    return null
  }
  if (/^[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?$/.test(trimmed)) {
    const value = Number(trimmed)
    if (Number.isFinite(value)) {
      return value
    }
  }
  return trimmed
}

function parseRangePair(
  startText: string,
  endText: string,
  label: string,
  options: { numericOnly?: boolean } = {},
): { value: [RangeBound, RangeBound] | null; error: string | null } {
  const start = parseBoundText(startText)
  const end = parseBoundText(endText)
  if (start === null && end === null) {
    return { value: null, error: null }
  }
  if (start === null || end === null) {
    return { value: null, error: `${label}需要同时填写起始与结束值。` }
  }
  if (options.numericOnly && (typeof start !== 'number' || typeof end !== 'number')) {
    return { value: null, error: `${label}必须填写数值。` }
  }
  if (typeof start !== typeof end) {
    return {
      value: null,
      error: `${label}的起始与结束必须是同一类型（数值或时间字符串）。`,
    }
  }
  if (typeof start === 'number' && typeof end === 'number' && start > end) {
    return { value: null, error: `${label}的起始值不能大于结束值。` }
  }
  return { value: [start, end], error: null }
}

export interface SelectionBuildResult {
  selection: SelectionRequest | null
  errors: string[]
}

export interface BuildSelectionArgs {
  variable: string | null
  dimensions: readonly string[]
  mapping: Record<RoleKey, string | null>
  ranges: RangeFormValues
}

/** 把表单与角色映射转换为可发送给后端的 Selection；无效时返回错误列表。 */
export function buildSelectionRequest({
  variable,
  dimensions,
  mapping,
  ranges,
}: BuildSelectionArgs): SelectionBuildResult {
  const errors: string[] = []
  if (!variable) {
    errors.push('请先选择数据变量。')
  }

  const mappingValidation = validateRoleMapping(mapping, dimensions)
  errors.push(...mappingValidation.errors)

  const timePair = parseRangePair(
    ranges.timeStart,
    ranges.timeEnd,
    '时间范围',
  )
  if (timePair.error) {
    errors.push(timePair.error)
  } else if (timePair.value && !mapping.time) {
    errors.push('填写时间范围前，请先为 time 选择实际维度。')
  }

  const latPair = parseRangePair(ranges.latMin, ranges.latMax, '纬度范围', {
    numericOnly: true,
  })
  if (latPair.error) {
    errors.push(latPair.error)
  } else if (latPair.value && !mapping.lat) {
    errors.push('填写纬度范围前，请先为 lat 选择实际维度。')
  }

  const lonPair = parseRangePair(ranges.lonMin, ranges.lonMax, '经度范围', {
    numericOnly: true,
  })
  if (lonPair.error) {
    errors.push(lonPair.error)
  } else if (lonPair.value && !mapping.lon) {
    errors.push('填写经度范围前，请先为 lon 选择实际维度。')
  }

  if (errors.length > 0 || !variable) {
    return { selection: null, errors }
  }

  const selection: SelectionRequest = {
    variable,
    dimensions: {
      time: mapping.time ?? null,
      lat: mapping.lat ?? null,
      lon: mapping.lon ?? null,
    },
  }
  if (timePair.value) {
    selection.time_range = timePair.value
  }
  if (latPair.value || lonPair.value) {
    selection.spatial_range = {}
    if (latPair.value) {
      selection.spatial_range.lat = latPair.value as [number, number]
    }
    if (lonPair.value) {
      selection.spatial_range.lon = lonPair.value as [number, number]
    }
  }
  return { selection, errors: [] }
}
