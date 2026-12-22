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

export interface DatasetUploadResponse {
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
