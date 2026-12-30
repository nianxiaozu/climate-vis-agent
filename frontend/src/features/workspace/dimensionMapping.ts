import type { RoleKey, VariableMetadata } from '../../api/types'

export const ROLE_KEYS: readonly RoleKey[] = ['time', 'lat', 'lon']

export const ROLE_LABELS: Record<RoleKey, string> = {
  time: '时间 (time)',
  lat: '纬度 (lat)',
  lon: '经度 (lon)',
}

export const ROLE_ALIASES: Record<RoleKey, readonly string[]> = {
  time: [
    'time',
    't',
    'date',
    'datetime',
    'year',
    'yr',
    'month',
    'mon',
    'day',
    'valid_time',
    'forecast_time',
    'timestamp',
    'ts',
  ],
  lat: ['lat', 'latitude', 'y', 'nav_lat', 'yc', 'ylat'],
  lon: ['lon', 'longitude', 'x', 'nav_lon', 'xc', 'xlon'],
}

export function normalizeDimensionName(name: string): string {
  return name.trim().toLowerCase().replace(/[\s-]+/g, '_')
}

export function emptyRoleMapping(): Record<RoleKey, string | null> {
  return { time: null, lat: null, lon: null }
}

export type RoleInferenceStatus =
  | 'none'
  | 'matched'
  | 'resolved-multiple'
  | 'ambiguous'

export interface RoleInferenceDetail {
  candidates: string[]
  selected: string | null
  status: RoleInferenceStatus
}

export interface DimensionInferenceResult {
  mapping: Record<RoleKey, string | null>
  details: Record<RoleKey, RoleInferenceDetail>
  hints: string[]
}

/**
 * 按变量维度顺序匹配别名（大小写不敏感）。
 * 一个角色命中多个维度时：若恰好一个维度名与该角色规范名一致则优先选择它，
 * 否则保持未映射并提示用户手动选择，绝不静默猜测。
 */
export function inferDimensionMapping(
  dimensions: readonly string[],
  fallbackDimensions: readonly string[] = [],
): DimensionInferenceResult {
  const mapping = emptyRoleMapping()
  const details = {} as Record<RoleKey, RoleInferenceDetail>
  const hints: string[] = []

  for (const role of ROLE_KEYS) {
    const aliases = new Set(ROLE_ALIASES[role])
    const matched = dimensions.filter((dimension) =>
      aliases.has(normalizeDimensionName(dimension)),
    )
    const candidates = matched.length ? matched : fallbackDimensions.filter((dimension) =>
      aliases.has(normalizeDimensionName(dimension)),
    )
    const canonical = normalizeDimensionName(role)
    const exact = candidates.filter(
      (dimension) => normalizeDimensionName(dimension) === canonical,
    )

    let selected: string | null = null
    let status: RoleInferenceStatus = 'none'
    if (candidates.length === 1) {
      selected = candidates[0]
      status = 'matched'
    } else if (candidates.length > 1) {
      if (exact.length === 1) {
        selected = exact[0]
        status = 'resolved-multiple'
        hints.push(
          `检测到多个 ${role} 候选维度：${candidates.join('、')}；已优先选择精确匹配的“${selected}”，可在“维度角色映射”中修改。`,
        )
      } else {
        status = 'ambiguous'
        hints.push(
          `检测到多个 ${role} 候选维度：${candidates.join('、')}；无法确定，请在“维度角色映射”中手动选择。`,
        )
      }
    }
    mapping[role] = selected
    details[role] = { candidates, selected, status }
  }

  return { mapping, details, hints }
}

export interface RoleMappingValidation {
  errors: string[]
  duplicateDimensions: string[]
  invalidDimensions: string[]
}

export function validateRoleMapping(
  mapping: Record<RoleKey, string | null>,
  dimensions: readonly string[],
): RoleMappingValidation {
  const errors: string[] = []
  const used = new Map<string, RoleKey[]>()
  const invalidDimensions: string[] = []
  for (const role of ROLE_KEYS) {
    const dimension = mapping[role]
    if (!dimension) continue
    if (!dimensions.includes(dimension)) {
      invalidDimensions.push(dimension)
      errors.push(`${role} 映射的维度“${dimension}”不在当前变量中。`)
    }
    const roles = used.get(dimension) ?? []
    roles.push(role)
    used.set(dimension, roles)
  }
  const duplicateDimensions: string[] = []
  for (const [dimension, roles] of used.entries()) {
    if (roles.length > 1) {
      duplicateDimensions.push(dimension)
      errors.push(`维度“${dimension}”不能同时映射到多个角色（${roles.join('、')}）。`)
    }
  }
  return { errors, duplicateDimensions, invalidDimensions }
}

export type ResultView = 'map' | 'chart'

type VariableShape = Pick<VariableMetadata, 'dimensions' | 'shape'>

export function varyingDimensions({ dimensions, shape }: VariableShape) {
  return dimensions.filter((_, index) => shape[index] !== 1)
}

export type VariableResultPlan =
  | { kind: 'spatial-field'; reduceDims: string[] }
  | { kind: 'regional-mean' }
  | { kind: 'variable'; reduceDims: string[]; singletonDims: string[] }
  | { kind: 'unavailable'; title: string; description?: string }

export function planVariableResult(
  view: ResultView,
  variable: VariableShape,
  mapping: Record<RoleKey, string | null>,
): VariableResultPlan {
  const dimensions = varyingDimensions(variable)
  const singletonDims = variable.dimensions.filter((_, index) => variable.shape[index] === 1)
  const fieldAxes = ROLE_KEYS.map((role) => mapping[role])
  if (view === 'map' && fieldAxes.every((dim) => dim && variable.dimensions.includes(dim))
    && new Set(fieldAxes).size === 3) {
    return { kind: 'spatial-field', reduceDims: variable.dimensions.filter((dim) => !fieldAxes.includes(dim)) }
  }
  if (view === 'map' && variable.dimensions.length === 2 && mapping.lat && mapping.lon
    && variable.dimensions.includes(mapping.lat) && variable.dimensions.includes(mapping.lon)) {
    return { kind: 'variable', reduceDims: [], singletonDims: [] }
  }
  if (dimensions.length === 0) {
    return { kind: 'unavailable', title: '变量没有可绘制的维度' }
  }
  if (dimensions.length === 1) {
    return view === 'map'
      ? { kind: 'unavailable', title: '一维数据无法查看空间场', description: '可通过「数据 → 查看序列」查看。' }
      : { kind: 'variable', reduceDims: [], singletonDims }
  }
  if (view === 'map' && dimensions.length === 2) {
    return { kind: 'variable', reduceDims: [], singletonDims }
  }

  const availableAxis = (role: RoleKey) => {
    const axis = mapping[role]
    return axis && dimensions.includes(axis) ? axis : null
  }
  const time = availableAxis('time')
  const lat = availableAxis('lat')
  const lon = availableAxis('lon')
  if (view === 'chart' && dimensions.length === 3 && singletonDims.length === 0 && time && lat && lon) {
    return { kind: 'regional-mean' }
  }
  if (view === 'map' && (!lat || !lon)) {
    return {
      kind: 'unavailable',
      title: '请完成维度角色映射',
      description: '在侧边栏指定纬度和经度对应的维度。',
    }
  }
  if (view === 'chart' && dimensions.length > 2 && !time) {
    return {
      kind: 'unavailable',
      title: '请完成维度角色映射',
      description: '在侧边栏指定时间对应的维度。',
    }
  }

  // 二维序列优先沿时间展示，其次选经度或数据的末维。
  const seriesAxis = time ?? lon ?? dimensions.at(-1)
  const axes = view === 'map' ? [lat, lon] : [seriesAxis]
  return { kind: 'variable', reduceDims: dimensions.filter((dim) => !axes.includes(dim)), singletonDims }
}
