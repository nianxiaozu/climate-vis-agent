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

export interface VariablePreviewResponse {
  shape: number[]
  values: JsonValue
}

export type RoleKey = 'time' | 'lat' | 'lon'

export interface SavedDimensionMapping {
  dimensions: Partial<Record<RoleKey, string | null>> | null
}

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

export type SpatialFieldMethod = 'climatology' | 'std' | 'difference'

export type SpatialFieldRequest = VariableDataRequest & (
  | { method: 'climatology' | 'std' }
  | { method: 'difference'; baseline_time_range: [RangeBound, RangeBound] }
)

export interface SpatialFieldResponse extends ClimatologyResponse {
  baseline_time_range: [RangeBound, RangeBound] | null
}

export type SpatialAnalysisMethod = 'eof' | 'trend' | 'linear-regression' | 'theil-sen'
  | 'correlation' | 'lag-correlation' | 'pattern-correlation' | 'skewness' | 'kurtosis'

export interface SpatialAnalysisRequest {
  method: SpatialAnalysisMethod
  selection: VariableDataRequest
  reference?: { dataset_id: string; selection: VariableDataRequest }
  modes?: number
  latitude_weighted?: boolean
  lags?: number[]
  significance_level?: number
}

export interface SpatialAnalysisLayer {
  key: string
  label: string
  units: string | null
  values: (number | null)[][]
  significant: boolean[][] | null
  explained_variance: number | null
  explained_variance_ratio: number | null
  coefficients: (number | null)[] | null
}

export interface SpatialAnalysisResponse {
  method: SpatialAnalysisMethod
  variable: string
  reference_variable: string | null
  lat: number[]
  lon: number[]
  time: RangeBound[]
  time_unit: string | null
  coefficient_units: string | null
  layers: SpatialAnalysisLayer[]
  significance_level: number
  pattern_correlation: number | null
  paired_cells: number | null
  cache_hit: boolean
  cache_key: string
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

export type ConfidenceLevel = 0.9 | 0.95 | 0.99
export type RegularMissingPolicy = 'error' | 'linear'
export type SpectrumMethod = 'periodogram' | 'redfit'
export type SpectrumWindow = 'rectangular' | 'welch' | 'hanning' | 'triangular' | 'blackmanharris'
export type PeriodMethod = 'spectral_peak' | 'autocorrelation'
export type EmdMethod = 'emd' | 'eemd'
export type EmdTimeStep = 'ns' | 'us' | 'ms' | 's' | 'm' | 'h' | 'D' | 'W' | 'M' | 'Y'
export type EmdSpline = 'cubic' | 'akima' | 'pchip' | 'cubic_hermite' | 'slinear' | 'quadratic' | 'linear'
export type WaveletMother = 'morlet' | 'paul' | 'dog'
export type WaveletSigtest = 'regular chi-square test' | 'time-average test' | 'scale-average test'

interface AnalysisRequest {
  selection: VariableDataRequest
  significance_level?: ConfidenceLevel
}

export interface PowerSpectrumRequest extends AnalysisRequest {
  method?: SpectrumMethod
  missing?: RegularMissingPolicy | 'drop'
  mctest?: boolean
  nsim?: number
  ofac?: number
  hifac?: number
  n50?: number
  iwin?: SpectrumWindow
  period_range?: [number, number] | null
}

export interface WaveletRequest extends AnalysisRequest {
  missing?: RegularMissingPolicy
  mother?: WaveletMother
  sigtest_global?: WaveletSigtest
  dj?: number
  pad?: number
  period_range?: [number, number] | null
}

export interface EmdRequest {
  selection: VariableDataRequest
  missing?: RegularMissingPolicy
  method?: EmdMethod
  time_step?: EmdTimeStep
  spline_kind?: EmdSpline
  max_imf?: number
  trials?: number
  separate_trends?: boolean
  noise_width?: number | null
  noise_seed?: number | null
}

export interface PeriodRequest extends AnalysisRequest {
  method?: PeriodMethod | 'both'
  missing?: RegularMissingPolicy
  period_range?: [number, number] | null
  seed?: number
}

export interface SummaryRequest {
  selection: VariableDataRequest
  quantiles?: number[]
  bins?: number
}

export interface TimeSeriesAnalysisResponse {
  variable: string
  time_unit: string
  sampling_interval: number | null
  sample_count: number
  time_range?: [RangeBound, RangeBound]
  cache_hit: boolean
  cache_key: string
}

export interface SummaryResponse extends TimeSeriesAnalysisResponse {
  unit: string | null
  total_count: number
  valid_count: number
  missing_count: number
  mean: number | null
  std: number | null
  variance: number | null
  minimum: number | null
  maximum: number | null
  range: number | null
  skewness: number | null
  kurtosis: number | null
  quantiles: Record<string, number | null>
  histogram: { edges: number[]; counts: number[] }
}

export interface PowerSpectrumResponse extends TimeSeriesAnalysisResponse {
  method: SpectrumMethod
  freq: number[]
  power: JsonValue
  dims: string[]
  coordinates: Record<string, JsonValue[]>
  thresholds: Record<'90' | '95' | '99', JsonValue>
  mctest: boolean
  hifac: number
  significance: number[] | null
  significance_level: ConfidenceLevel | null
}

export interface WaveletResponse extends TimeSeriesAnalysisResponse {
  time: CoordinateValue[]
  period: number[]
  power: number[][]
  significance: number[][]
  coi: number[]
  mother: WaveletMother
  significance_level: ConfidenceLevel
  lag1: number
  global_ws?: number[]
  global_signif?: number[]
}

export interface EmdVarianceContribution {
  original_ratio: number | null
  normalized_ratio: number | null
}

export interface EmdResponse extends TimeSeriesAnalysisResponse {
  method: EmdMethod
  time: RangeBound[]
  unit: string | null
  input: number[]
  components: Record<string, number[]>
  variance_contributions: Record<string, EmdVarianceContribution>
  noise_width: number | null
}

export interface PeriodPeak {
  period: number
  statistic: number
  p_value: number
}

export interface PeriodResponse extends TimeSeriesAnalysisResponse {
  period: number | null
  method: PeriodMethod | 'both'
  period_range: [number, number]
  significance_level: ConfidenceLevel
  peaks: Partial<Record<PeriodMethod, PeriodPeak[]>>
  significance: {
    model: 'ar1_monte_carlo'
    p_value: number
    level: ConfidenceLevel
    significant: boolean
    simulations: number
    seed: number
    lag1: number
  } | null
}

export interface AgentChatRequest {
  message: string
  conversation_id?: string
  create_conversation?: boolean
  context: {
    dataset_id: string | null
    selection: VariableDataRequest | null
    reference_datasets?: { dataset_id: string; selection: VariableDataRequest | null }[]
  }
}

export interface AgentToolCall {
  id: string
  name: string
  arguments: Record<string, JsonValue>
  duration_ms: number
  error: { code: string; message: string; details: Record<string, JsonValue> } | null
}

interface AgentDatasetField {
  name: string
  dimensions: string[]
  shape: number[]
  dtype: string
  units: string | null
  calendar: string | null
}

export type AgentToolResult = {
  tool_call_id: string
  dataset_id: string
} & (
  | {
    tool: 'inspect_dataset'
    data: {
      filename: string
      variable_count: number
      coordinate_count: number
      variables: AgentDatasetField[]
      coordinates: AgentDatasetField[]
    }
  }
  | ({
    selection: VariableDataRequest
    input_result_id?: string | null
  } & (
    | { tool: 'identify_period'; data: PeriodResponse }
    | { tool: 'summarize_series'; data: SummaryResponse }
    | {
      tool: 'spatial_analysis'
      reference: SpatialAnalysisRequest['reference'] | null
      reference_filename: string | null
      data: SpatialAnalysisResponse
    }
    | { tool: 'power_spectrum'; period_range: [number, number] | null; data: PowerSpectrumResponse }
    | { tool: 'wavelet_analysis'; period_range: [number, number] | null; data: WaveletResponse }
    | { tool: 'emd_decomposition'; data: EmdResponse }
  ))
  | { tool: 'preview_preprocessing'; selection: SelectionRequest; data: PreprocessResponse; result_id?: string | null }
  | AgentPlotResult
)

export interface AgentPlotSelection {
  tool_call_id: string
  tool: 'plot_time_series' | 'plot_spatial_field'
  dataset_id: string
  selection: VariableDataRequest
  dimension_options?: Partial<Record<RoleKey, string[]>>
  required_roles?: RoleKey[] | null
}

export interface AgentPlotResult extends AgentPlotSelection {
  data: VariableDataResponse
}

export interface ResumePlotRequest {
  tool_call_id: string
  dimensions: Partial<Record<RoleKey, string | null>>
  replace?: boolean
}

export type ChatTimelineEntry = { type: 'reply'; text: string } | { type: 'tool'; id: string }

export interface AgentChatResponse {
  status: 'completed' | 'limit_reached' | 'awaiting_mapping'
  answer: string
  reasoning_summary?: string | null
  timeline?: ChatTimelineEntry[]
  tool_calls: AgentToolCall[]
  results: AgentToolResult[]
  plot_checkpoints?: AgentPlotSelection[]
  turn_id?: number | null
}

export type AgentStreamProgress =
  | { type: 'model_started' }
  | { type: 'answer_delta' | 'reasoning_delta'; text: string }
  | { type: 'tool_started'; call: AgentToolCall }
  | { type: 'tool_finished'; call: AgentToolCall; result: AgentToolResult | null; checkpoint: AgentPlotSelection | null }

export type AgentStreamEvent = AgentStreamProgress
  | { type: 'completed'; response: AgentChatResponse }
  | { type: 'error'; status: number; error: { code: string; message: string; details: Record<string, JsonValue> } }

export interface AgentConversation {
  id: string
  title: string
  updated_at: string
}

export interface AgentConversationHistory {
  turns: {
    id: number
    message: string
    context: AgentChatRequest['context']
    filename: string | null
    created_at: string
    response: AgentChatResponse | null
    error: { code: string; message: string } | null
  }[]
  next_before: number | null
}

export interface LlmSettings {
  model_name: string
  base_url: string
  reasoning_summary: boolean
  has_api_key: boolean
}

export type LlmSettingsUpdate = Omit<LlmSettings, 'has_api_key'> & { api_key?: string }
