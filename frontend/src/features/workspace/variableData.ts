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
