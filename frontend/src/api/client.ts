import type {
  AgentChatRequest,
  AgentChatResponse,
  AgentConversation,
  AgentConversationHistory,
  ClimatologyResponse,
  DatasetItem,
  DatasetMetadata,
  EmdRequest,
  EmdResponse,
  HealthResponse,
  JsonValue,
  LlmSettings,
  LlmSettingsUpdate,
  PeriodRequest,
  PeriodResponse,
  PowerSpectrumRequest,
  PowerSpectrumResponse,
  PreprocessRequest,
  PreprocessResponse,
  RegionalMeanResponse,
  ResumePlotRequest,
  SavedDimensionMapping,
  SelectionRequest,
  SpatialAnalysisRequest,
  SpatialAnalysisResponse,
  SpatialFieldRequest,
  SpatialFieldResponse,
  SummaryRequest,
  SummaryResponse,
  VariableDataRequest,
  VariableDataResponse,
  VariablePreviewResponse,
  WaveletRequest,
  WaveletResponse,
} from './types'

const API_BASE = '/api/v1'

interface ApiErrorOptions {
  status: number
  code: string
  details?: Record<string, JsonValue>
}

export class ApiError extends Error {
  readonly status: number
  readonly code: string
  readonly details: Record<string, JsonValue>

  constructor(message: string, options: ApiErrorOptions) {
    super(message)
    this.name = 'ApiError'
    this.status = options.status
    this.code = options.code
    this.details = options.details ?? {}
  }
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

export function isAbortError(error: unknown): boolean {
  return (
    typeof error === 'object' &&
    error !== null &&
    'name' in error &&
    error.name === 'AbortError'
  )
}

async function readApiError(response: Response): Promise<ApiError> {
  let payload: unknown = null
  try {
    payload = await response.json()
  } catch {
    // Fall back to a status-based error for non-JSON responses.
  }

  const error = isRecord(payload) && isRecord(payload.error) ? payload.error : null
  const code =
    error && typeof error.code === 'string' ? error.code : 'HTTP_ERROR'
  const message =
    error && typeof error.message === 'string'
      ? error.message
      : `请求失败（HTTP ${response.status}）。`
  const details =
    error && isRecord(error.details)
      ? (error.details as Record<string, JsonValue>)
      : {}

  return new ApiError(message, {
    status: response.status,
    code,
    details,
  })
}

async function fetchOrNetworkError(
  input: string,
  init?: RequestInit,
): Promise<Response> {
  try {
    return await fetch(input, init)
  } catch (error) {
    if (isAbortError(error)) {
      throw error
    }
    throw new ApiError('无法连接后端服务，请确认 FastAPI 已启动。', {
      status: 0,
      code: 'NETWORK_ERROR',
    })
  }
}

async function requestJson<T>(path: string, init?: RequestInit): Promise<T> {
  const headers = new Headers(init?.headers)
  headers.set('Accept', 'application/json')

  const response = await fetchOrNetworkError(`${API_BASE}${path}`, {
    ...init,
    headers,
  })
  if (!response.ok) {
    throw await readApiError(response)
  }

  try {
    return (await response.json()) as T
  } catch {
    throw new ApiError('后端返回了无法解析的 JSON。', {
      status: response.status,
      code: 'INVALID_RESPONSE',
    })
  }
}

export function getApiHealth(signal?: AbortSignal): Promise<HealthResponse> {
  return requestJson<HealthResponse>('/health', { signal })
}

export function getDatasetList(
  signal?: AbortSignal,
): Promise<DatasetItem[]> {
  return requestJson<DatasetItem[]>('/datasets/datalist', { signal })
}

export function uploadDataset(
  file: File,
  signal?: AbortSignal,
): Promise<DatasetItem> {
  const body = new FormData()
  body.append('file', file)
  return requestJson<DatasetItem>('/datasets/upload', {
    method: 'POST',
    body,
    signal,
  })
}

export function getDatasetMetadata(
  datasetId: string,
  signal?: AbortSignal,
): Promise<DatasetMetadata> {
  return requestJson<DatasetMetadata>(
    `/datasets/${encodeURIComponent(datasetId)}`,
    { signal },
  )
}

function dimensionMappingPath(datasetId: string, variable: string) {
  return `/datasets/${encodeURIComponent(datasetId)}/dimension-mapping?variable=${encodeURIComponent(variable)}`
}

export function getDimensionMapping(
  datasetId: string, variable: string, signal?: AbortSignal,
): Promise<SavedDimensionMapping> {
  return requestJson(dimensionMappingPath(datasetId, variable), { signal, cache: 'no-store' })
}

export function saveDimensionMapping(
  datasetId: string, variable: string, dimensions: NonNullable<SavedDimensionMapping['dimensions']>,
): Promise<SavedDimensionMapping> {
  return requestJson(dimensionMappingPath(datasetId, variable), {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ dimensions }),
  })
}

export function getVariablePreview(
  datasetId: string,
  variable: string,
  signal?: AbortSignal,
): Promise<VariablePreviewResponse> {
  return requestJson<VariablePreviewResponse>(
    `/datasets/${encodeURIComponent(datasetId)}/variable-preview?variable=${encodeURIComponent(variable)}`,
    { signal },
  )
}

export async function downloadDatasetFile(
  datasetId: string,
  signal?: AbortSignal,
): Promise<Blob> {
  const response = await fetchOrNetworkError(
    `${API_BASE}/datasets/download/${encodeURIComponent(datasetId)}`,
    { signal },
  )
  if (!response.ok) {
    throw await readApiError(response)
  }
  return response.blob()
}

export async function deleteDataset(
  datasetId: string,
  signal?: AbortSignal,
): Promise<void> {
  const response = await fetchOrNetworkError(
    `${API_BASE}/datasets/delete/${encodeURIComponent(datasetId)}`,
    { method: 'DELETE', signal },
  )
  if (!response.ok) {
    throw await readApiError(response)
  }
}

function postDatasetJson<T>(
  datasetId: string,
  action: 'variable-data?include_aliases=false' | 'climatology' | 'spatial-field' | 'regional-mean' | 'preprocess' | 'preprocess/save'
    | 'analysis/power-spectrum' | 'analysis/wavelet' | 'analysis/emd' | 'analysis/period' | 'analysis/summary' | 'analysis/spatial',
  body: SelectionRequest | VariableDataRequest | SpatialFieldRequest | PreprocessRequest
    | PowerSpectrumRequest | WaveletRequest | EmdRequest | PeriodRequest | SummaryRequest | SpatialAnalysisRequest,
  signal?: AbortSignal,
): Promise<T> {
  return requestJson<T>(
    `/datasets/${encodeURIComponent(datasetId)}/${action}`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
      signal,
    },
  )
}

export function previewPreprocess(datasetId: string, body: PreprocessRequest, signal?: AbortSignal) {
  return postDatasetJson<PreprocessResponse>(datasetId, 'preprocess', body, signal)
}

export function savePreprocess(datasetId: string, body: PreprocessRequest) {
  return postDatasetJson<DatasetItem>(datasetId, 'preprocess/save', body)
}

export function getVariableData(
  datasetId: string,
  body: VariableDataRequest,
  signal?: AbortSignal,
): Promise<VariableDataResponse> {
  return postDatasetJson<VariableDataResponse>(
    datasetId,
    'variable-data?include_aliases=false',
    body,
    signal,
  )
}

export function getClimatology(
  datasetId: string,
  body: SelectionRequest,
  signal?: AbortSignal,
): Promise<ClimatologyResponse> {
  return postDatasetJson<ClimatologyResponse>(
    datasetId,
    'climatology',
    body,
    signal,
  )
}

export function getRegionalMean(
  datasetId: string,
  body: SelectionRequest,
  signal?: AbortSignal,
): Promise<RegionalMeanResponse> {
  return postDatasetJson<RegionalMeanResponse>(
    datasetId,
    'regional-mean',
    body,
    signal,
  )
}

export function getSpatialField(datasetId: string, body: SpatialFieldRequest, signal?: AbortSignal) {
  return postDatasetJson<SpatialFieldResponse>(datasetId, 'spatial-field', body, signal)
}

export function getSpatialAnalysis(datasetId: string, body: SpatialAnalysisRequest, signal?: AbortSignal) {
  return postDatasetJson<SpatialAnalysisResponse>(datasetId, 'analysis/spatial', body, signal)
}

export function getPowerSpectrum(datasetId: string, body: PowerSpectrumRequest, signal?: AbortSignal) {
  return postDatasetJson<PowerSpectrumResponse>(datasetId, 'analysis/power-spectrum', body, signal)
}

export async function getWavelet(datasetId: string, body: WaveletRequest, signal?: AbortSignal) {
  try {
    return await postDatasetJson<WaveletResponse>(datasetId, 'analysis/wavelet', body, signal)
  } catch (error) {
    if (error instanceof ApiError && error.code === 'VALIDATION_ERROR') {
      const { errors } = error.details
      if (Array.isArray(errors) && errors.some((issue) => isRecord(issue) && issue.type === 'extra_forbidden'
        && Array.isArray(issue.loc) && issue.loc.at(-1) === 'sigtest_global')) {
        throw new ApiError('当前后端尚未加载全局谱显著性检验参数。可选择「时间平均检验」继续，或重启后端以加载当前代码。', error)
      }
    }
    throw error
  }
}

export function getEmd(datasetId: string, body: EmdRequest, signal?: AbortSignal) {
  return postDatasetJson<EmdResponse>(datasetId, 'analysis/emd', body, signal)
}

export function getPeriod(datasetId: string, body: PeriodRequest, signal?: AbortSignal) {
  return postDatasetJson<PeriodResponse>(datasetId, 'analysis/period', body, signal)
}

export function getSummary(datasetId: string, body: SummaryRequest, signal?: AbortSignal) {
  return postDatasetJson<SummaryResponse>(datasetId, 'analysis/summary', body, signal)
}

export function sendAgentMessage(body: AgentChatRequest, signal?: AbortSignal): Promise<AgentChatResponse> {
  return requestJson<AgentChatResponse>('/agent/chat', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
    signal,
  })
}

export function resumeAgentPlot(
  conversationId: string, turnId: number, body: ResumePlotRequest, signal?: AbortSignal,
): Promise<AgentChatResponse> {
  return requestJson<AgentChatResponse>(
    `/agent/conversations/${encodeURIComponent(conversationId)}/turns/${turnId}/resume-plot`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
      signal,
    },
  )
}

export async function deleteAgentConversation(id: string, signal?: AbortSignal): Promise<void> {
  const response = await fetchOrNetworkError(`${API_BASE}/agent/conversations/${encodeURIComponent(id)}`, {
    method: 'DELETE', signal,
  })
  if (!response.ok) throw await readApiError(response)
}

export function getAgentConversations(signal?: AbortSignal): Promise<AgentConversation[]> {
  return requestJson<AgentConversation[]>('/agent/conversations', { signal })
}

export function getAgentConversationHistory(
  id: string, before?: number, signal?: AbortSignal,
): Promise<AgentConversationHistory> {
  const path = `/agent/conversations/${encodeURIComponent(id)}/turns`
  return requestJson<AgentConversationHistory>(before === undefined ? path : `${path}?before=${before}`, { signal })
}

export function getLlmSettings(signal?: AbortSignal): Promise<LlmSettings> {
  return requestJson('/settings/llm', { signal, cache: 'no-store' })
}

export function saveLlmSettings(body: LlmSettingsUpdate): Promise<LlmSettings> {
  return requestJson('/settings/llm', {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  })
}

export function testLlmConnection(body: LlmSettingsUpdate): Promise<{ message: string }> {
  return requestJson('/settings/llm/test', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  })
}

export const userAvatarUrl = `${API_BASE}/settings/avatar`

export function getUserAvatarSelection(signal?: AbortSignal): Promise<{ preset: number | null }> {
  return requestJson('/settings/avatar/selection', { signal })
}

export async function uploadUserAvatar(image: Blob): Promise<void> {
  const response = await fetchOrNetworkError(userAvatarUrl, { method: 'PUT', body: image })
  if (!response.ok) throw await readApiError(response)
}

export async function selectUserAvatar(preset: number): Promise<void> {
  const response = await fetchOrNetworkError(`${userAvatarUrl}/preset/${preset}`, { method: 'PUT' })
  if (!response.ok) throw await readApiError(response)
}

export async function resetUserAvatar(): Promise<void> {
  const response = await fetchOrNetworkError(userAvatarUrl, { method: 'DELETE' })
  if (!response.ok) throw await readApiError(response)
}
