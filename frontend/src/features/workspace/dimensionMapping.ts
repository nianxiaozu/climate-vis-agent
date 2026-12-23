import type { RoleKey } from '../../api/types'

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
): DimensionInferenceResult {
  const mapping = emptyRoleMapping()
  const details = {} as Record<RoleKey, RoleInferenceDetail>
  const hints: string[] = []

  for (const role of ROLE_KEYS) {
    const aliases = new Set(ROLE_ALIASES[role])
    const candidates = dimensions.filter((dimension) =>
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
  const duplicateDimensions = Array.from(used.entries())
    .filter(([, roles]) => roles.length > 1)
    .map(([dimension]) => dimension)
  for (const [dimension, roles] of used.entries()) {
    if (roles.length > 1) {
      errors.push(`维度“${dimension}”不能同时映射到多个角色（${roles.join('、')}）。`)
    }
  }
  return { errors, duplicateDimensions, invalidDimensions }
}

export type VariableBranchKind =
  | 'series'
  | 'field-2d'
  | 'spatial-3d'
  | 'mapping-required'
  | 'unsupported'

export interface VariableBranchInfo {
  kind: VariableBranchKind
  canRenderMap: boolean
  canRenderChart: boolean
  canRenderAnalysis: boolean
  missingRoles: RoleKey[]
  message: string | null
}

/**
 * 仅基于当前选中变量的维度列表判定可用视图。
 * - 1D：图表视图序列（无地图）
 * - 2D：分析视图空间场 + 可选 reduce_dims 平均序列
 * - 3D：必须完整映射 time/lat/lon 且三者覆盖全部维度 → 地图/图表
 * - >3D 或标量：暂不支持当前后端分析接口
 */
export function determineVariableBranch(
  dimensions: readonly string[],
  mapping: Record<RoleKey, string | null>,
): VariableBranchInfo {
  if (dimensions.length === 0) {
    return {
      kind: 'unsupported',
      canRenderMap: false,
      canRenderChart: false,
      canRenderAnalysis: false,
      missingRoles: [],
      message: '标量变量没有可展开的维度，暂不支持绘图。',
    }
  }
  if (dimensions.length === 1) {
    return {
      kind: 'series',
      canRenderMap: false,
      canRenderChart: true,
      canRenderAnalysis: false,
      missingRoles: [],
      message: null,
    }
  }
  if (dimensions.length === 2) {
    return {
      kind: 'field-2d',
      canRenderMap: false,
      canRenderChart: false,
      canRenderAnalysis: true,
      missingRoles: [],
      message: null,
    }
  }
  if (dimensions.length > 3) {
    return {
      kind: 'unsupported',
      canRenderMap: false,
      canRenderChart: false,
      canRenderAnalysis: false,
      missingRoles: [],
      message: `当前变量有 ${dimensions.length} 个维度；气候态/区域平均接口仅支持恰好由 time、lat、lon 三个维度组成的变量。`,
    }
  }

  const missingRoles = ROLE_KEYS.filter((role) => !mapping[role])
  if (missingRoles.length > 0) {
    return {
      kind: 'mapping-required',
      canRenderMap: false,
      canRenderChart: false,
      canRenderAnalysis: false,
      missingRoles,
      message: `请在侧边栏完成 time / lat / lon 维度角色映射（尚未映射：${missingRoles.join('、')}）。`,
    }
  }

  const validation = validateRoleMapping(mapping, dimensions)
  const mapped = new Set(
    ROLE_KEYS.map((role) => mapping[role]).filter(
      (dimension): dimension is string => dimension !== null,
    ),
  )
  if (validation.errors.length > 0) {
    return {
      kind: 'mapping-required',
      canRenderMap: false,
      canRenderChart: false,
      canRenderAnalysis: false,
      missingRoles: [],
      message: validation.errors[0],
    }
  }
  if (
    mapped.size !== 3 ||
    mapped.size !== dimensions.length ||
    dimensions.some((dimension) => !mapped.has(dimension))
  ) {
    return {
      kind: 'mapping-required',
      canRenderMap: false,
      canRenderChart: false,
      canRenderAnalysis: false,
      missingRoles: [],
      message: 'time、lat、lon 必须三个角色互不重复地覆盖该变量的全部三个维度。',
    }
  }

  return {
    kind: 'spatial-3d',
    canRenderMap: true,
    canRenderChart: true,
    canRenderAnalysis: false,
    missingRoles: [],
    message: null,
  }
}
