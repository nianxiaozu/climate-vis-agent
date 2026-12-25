export type JsonValue =
  | string
  | number
  | boolean
  | null
  | JsonValue[]
  | { [key: string]: JsonValue }

export interface HealthResponse {
  status: 'ok'
}

export interface DatasetItem {
  dataset_id: string
  filename: string
}

export interface VariableMetadata {
  name: string
  dimensions: string[]
  shape: number[]
  dtype: string
  attributes: Record<string, JsonValue>
}

export interface DatasetMetadata {
  filename: string
  dimensions: Record<string, number>
  variables: VariableMetadata[]
  coordinates: VariableMetadata[]
  attributes: Record<string, JsonValue>
}

export type RoleKey = 'time' | 'lat' | 'lon'

export type RangeBound = number | string

export type CoordinateValue = number | string | null

export interface SelectionRequest {
  variable: string
  dimensions: Record<string, string | null>
  time_range?: [RangeBound, RangeBound] | null
  spatial_range?: {
    lat?: [number, number] | null
    lon?: [number, number] | null
  } | null
}

export interface VariableDataRequest extends SelectionRequest {
  reduce_dims?: string[] | null
}

export interface PreprocessOperation {
  op: string
  params: Record<string, JsonValue>
}

export interface PreprocessRequest {
  selection: SelectionRequest
  operations: PreprocessOperation[]
}

export interface PreprocessResponse extends VariableDataResponse {
  operations: PreprocessOperation[]
  cache_key: string
}

export interface VariableDataResponse {
  variable: string
  dimensions: Record<string, string | null>
  dims: string[]
  coordinates: Record<string, JsonValue[]>
  values: JsonValue
  units: string | null
  long_name: string | null
  shape: number[]
  cache_hit: boolean
}

export interface ClimatologyResponse {
  lat: CoordinateValue[]
  lon: CoordinateValue[]
  values: (number | null)[][]
  time_count: number
  units: string | null
  long_name: string | null
  cache_hit: boolean
  cache_key?: string
}

export interface RegionalMeanResponse {
  time: CoordinateValue[]
  values: (number | null)[]
  overall_mean: number | null
  units: string | null
  long_name: string | null
  climatology_cache_hit: boolean
  cache_hit: boolean
}
