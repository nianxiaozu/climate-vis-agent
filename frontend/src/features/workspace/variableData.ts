import type {
  CoordinateValue,
  JsonValue,
  RoleKey,
  VariableDataResponse,
} from '../../api/types'
import { ROLE_KEYS } from './dimensionMapping'

export function getVariableCoordinate(
  response: VariableDataResponse,
  dimension: string,
): CoordinateValue[] {
  return response.coordinates[dimension].map((item) =>
    typeof item === 'number' || item === null ? item : String(item),
  )
}

export function dimensionLabel(
  mapping: Record<RoleKey, string | null>,
  dimension: string,
): string {
  const role = ROLE_KEYS.find((key) => mapping[key] === dimension)
  return role && role !== dimension ? `${dimension} (${role})` : dimension
}

export function squeezeVariableData(
  response: VariableDataResponse,
  singletonDims: readonly string[],
): VariableDataResponse {
  if (!singletonDims.length) return response

  const axes = response.dims.map((dim) => singletonDims.includes(dim))
  const lastSingleton = axes.lastIndexOf(true)
  function squeeze(values: JsonValue, axis: number): JsonValue {
    if (axis > lastSingleton || !Array.isArray(values)) return values
    if (axes[axis]) return squeeze(values[0], axis + 1)
    return values.map((child) => squeeze(child, axis + 1))
  }

  const dims = response.dims.filter((_, axis) => !axes[axis])
  return {
    ...response,
    dims,
    shape: response.shape.filter((_, axis) => !axes[axis]),
    coordinates: Object.fromEntries(dims.map((dim) => [dim, response.coordinates[dim]])),
    values: squeeze(response.values, 0),
  }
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
  return values.map(asNumericVector)
}

export function matrixRange(values: (number | null)[][]) {
  let min = Infinity
  let max = -Infinity
  for (const row of values) {
    for (const value of row) {
      if (value === null) continue
      min = Math.min(min, value)
      max = Math.max(max, value)
    }
  }
  return min === Infinity ? null : { min, max }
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
