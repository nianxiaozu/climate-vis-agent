import type {
  CoordinateValue,
  JsonValue,
  RoleKey,
  VariableDataResponse,
} from '../../api/types'
import { ROLE_KEYS } from './dimensionMapping'

function asCoordinateValues(value: JsonValue[] | undefined): CoordinateValue[] {
  if (!Array.isArray(value)) {
    return []
  }
  return value.map((item): CoordinateValue => {
    if (
      typeof item === 'number' ||
      typeof item === 'string' ||
      item === null
    ) {
      return item
    }
    return String(item)
  })
}

export function getVariableDataDims(response: VariableDataResponse): string[] {
  if (Array.isArray(response.dims) && response.dims.length > 0) {
    return response.dims.map(String)
  }
  if (response.coordinates) {
    const nested = Object.keys(response.coordinates)
    if (nested.length > 0) {
      return nested
    }
  }
  // 兼容只返回“顶层坐标数组”的响应：按响应 dimensions 映射找实际维度名。
  const record = response as unknown as Record<string, unknown>
  const direct: string[] = []
  for (const role of ROLE_KEYS) {
    const dimension = response.dimensions[role]
    if (
      typeof dimension === 'string' &&
      (Array.isArray(record[dimension]) || Array.isArray(record[role]))
    ) {
      direct.push(dimension)
    }
  }
  if (direct.length === response.shape.length) {
    return direct
  }
  return []
}

export function getVariableCoordinate(
  response: VariableDataResponse,
  dimension: string,
  mapping: Record<RoleKey, string | null>,
): CoordinateValue[] {
  const nested = response.coordinates?.[dimension]
  if (Array.isArray(nested)) {
    return asCoordinateValues(nested)
  }
  const record = response as unknown as Record<string, unknown>
  const direct = record[dimension]
  if (Array.isArray(direct)) {
    return asCoordinateValues(direct as JsonValue[])
  }
  const role = ROLE_KEYS.find((key) => mapping[key] === dimension)
  if (role) {
    const alias = record[role]
    if (Array.isArray(alias)) {
      return asCoordinateValues(alias as JsonValue[])
    }
  }
  return []
}

export function getRoleForDimension(
  mapping: Record<RoleKey, string | null>,
  dimension: string,
): RoleKey | null {
  return ROLE_KEYS.find((role) => mapping[role] === dimension) ?? null
}

export function asNumericVector(
  values: JsonValue,
): (number | null)[] {
  if (!Array.isArray(values)) {
    return []
  }
  return values.map((value) =>
    typeof value === 'number' && Number.isFinite(value) ? value : null,
  )
}

export function asNumericMatrix(
  values: JsonValue,
): (number | null)[][] {
  if (!Array.isArray(values)) {
    return []
  }
  return values.map((row) =>
    Array.isArray(row)
      ? row.map((value) =>
          typeof value === 'number' && Number.isFinite(value) ? value : null,
        )
      : [],
  )
}

/** 把二维响应值（按 dims 顺序）重排为 [lat][lon] 或通用 [rowDim0][colDim1]。 */
export function transposeMatrix(
  values: (number | null)[][],
  rows: number,
  columns: number,
): (number | null)[][] {
  return Array.from({ length: rows }, (_, rowIndex) =>
    Array.from(
      { length: columns },
      (__, columnIndex) => values[columnIndex]?.[rowIndex] ?? null,
    ),
  )
}
