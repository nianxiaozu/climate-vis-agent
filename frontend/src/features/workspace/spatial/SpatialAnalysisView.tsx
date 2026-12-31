import { useMemo, useState } from 'react'

import { getDatasetMetadata, getSpatialAnalysis } from '../../../api/client'
import type {
  RoleKey, SelectionRequest, SpatialAnalysisMethod, SpatialAnalysisRequest, VariableMetadata,
} from '../../../api/types'
import { AppButton } from '../../../components/common/AppButton'
import { EmptyState } from '../../../components/common/EmptyState'
import type { SpatialAnalysisView as SpatialView } from '../../registry'
import { parseRangePair } from '../analysisSelection'
import { useDatasetSession } from '../DatasetSessionContext'
import { inferDimensionMapping, ROLE_LABELS, varyingDimensions } from '../dimensionMapping'
import { useAbortableQuery } from '../useAbortableQuery'
import { isNumericDtype } from '../variableData'
import { useWorkspaceAnalysis } from '../WorkspaceAnalysisContext'
import { RequestError, RequestLoading } from '../WorkspaceRequestFeedback'
import styles from '../timeseries/timeseries.module.css'
import { SpatialAnalysisResult } from './SpatialAnalysisResult'

const METHODS: Record<SpatialView, readonly (readonly [SpatialAnalysisMethod, string])[]> = {
  eof: [['eof', 'EOF 分解']],
  'spatial-trend': [['trend', '线性趋势与 MK 检验']],
  'spatial-regression': [['linear-regression', '线性回归'], ['theil-sen', 'Theil–Sen 斜率']],
  'spatial-correlation': [['correlation', 'Pearson 相关'], ['lag-correlation', '滞后相关']],
  'pattern-correlation': [['pattern-correlation', '型态相关']],
  'spatial-moments': [['skewness', '偏度'], ['kurtosis', '峰度']],
}

const METADATA_QUERY = {}
const FIELD_ROLES = ['time', 'lat', 'lon'] as const
const PATTERN_ROLES = ['lat', 'lon'] as const
const SERIES_ROLES = ['time'] as const

function loadMetadata(datasetId: string, _params: object, signal: AbortSignal) {
  return getDatasetMetadata(datasetId, signal)
}

function referenceSeriesCandidate(variable: VariableMetadata): boolean {
  if (!isNumericDtype(variable.dtype)) return false
  const varying = varyingDimensions(variable)
  if (varying.length === 0) return false
  const inferredTime = inferDimensionMapping(variable.dimensions).mapping.time
  return inferredTime ? varying.includes(inferredTime) : varying.length === 1
}

function referenceSeriesAxis(variable: VariableMetadata): string | null {
  const varying = varyingDimensions(variable)
  const inferredTime = inferDimensionMapping(variable.dimensions).mapping.time
  if (inferredTime && varying.includes(inferredTime)) return inferredTime
  return varying[0] ?? variable.dimensions[0] ?? null
}

function withReduction(selection: SelectionRequest, variable: VariableMetadata, pattern: boolean) {
  const { time, lat, lon } = selection.dimensions
  const axes = [time, lat, lon].filter(Boolean)
  if (pattern && axes.length !== variable.dimensions.length) {
    const unmapped = varyingDimensions(variable).filter((dim) => !axes.includes(dim))
    if (unmapped.length && !time) return null
  }
  const reduceDims = variable.dimensions.filter((dim) => !axes.includes(dim))
  return reduceDims.length ? { ...selection, reduce_dims: reduceDims } : selection
}

function readLags(text: string) {
  const entries = text.trim().split(/\s*[,，]\s*|\s+/)
  const steps = entries.map(Number)
  return entries.every((entry) => /^[-+]?\d+$/.test(entry)) && steps.length <= 13 && new Set(steps).size === steps.length
    && steps.every((step) => Number.isInteger(step) && Math.abs(step) <= 120) ? steps : null
}

export function SpatialAnalysisView({ view }: { view: SpatialView }) {
  const { dataset, datasets, metadata, phase, isDeleting } = useDatasetSession()
  const { selectedVariable, selectionResult } = useWorkspaceAnalysis()
  const methods = METHODS[view]
  const [method, setMethod] = useState<SpatialAnalysisMethod>(methods[0][0])
  const [referenceDataset, setReferenceDataset] = useState('')
  const [referenceName, setReferenceName] = useState('')
  const [overrides, setOverrides] = useState<Partial<SelectionRequest['dimensions']>>({})
  const [referenceStart, setReferenceStart] = useState('')
  const [referenceEnd, setReferenceEnd] = useState('')
  const [modes, setModes] = useState('3')
  const [weighted, setWeighted] = useState(true)
  const [lags, setLags] = useState('-1, 0, 1')
  const [alpha, setAlpha] = useState(0.05)
  const [submission, setSubmission] = useState<{ body: SpatialAnalysisRequest } | null>(null)
  const datasetId = dataset?.dataset_id
  const pattern = method === 'pattern-correlation'
  const paired = pattern || view === 'spatial-regression' || view === 'spatial-correlation'
  const inlineReference = view === 'spatial-regression' || view === 'spatial-correlation'
  const referenceId = referenceDataset || datasetId
  const sameDataset = referenceId === datasetId
  const metadataQuery = useAbortableQuery(referenceId, paired && !sameDataset ? METADATA_QUERY : null, loadMetadata)
  const referenceMetadata = sameDataset ? metadata : metadataQuery.data
  const candidates = referenceMetadata?.variables.filter((variable) => pattern
    ? isNumericDtype(variable.dtype) && variable.dimensions.length >= 2
    : referenceSeriesCandidate(variable)) ?? []
  const singleReference = candidates.length === 1
  const referenceVariable = singleReference ? candidates[0] : candidates.find(({ name }) => name === referenceName)
  const referenceMapping = useMemo(() => {
    if (!referenceVariable) return null
    const dims = referenceVariable.dimensions
    const inferred = inferDimensionMapping(dims).mapping
    if (!pattern) {
      return { time: overrides.time ?? referenceSeriesAxis(referenceVariable), lat: null, lon: null }
    }
    return { ...inferred, ...overrides }
  }, [referenceVariable, pattern, overrides])
  const baseline = useMemo(() => parseRangePair(referenceStart, referenceEnd, '参考时段'), [referenceStart, referenceEnd])
  const lagSteps = useMemo(() => readLags(lags), [lags])
  const targetRoles = pattern ? PATTERN_ROLES : FIELD_ROLES
  const input = selectionResult.selection
  const targetValid = input && targetRoles.every((role) => input.dimensions[role])
  const parsedModes = Number(modes)
  const optionsError = method === 'eof' && (!Number.isInteger(parsedModes) || parsedModes < 1 || parsedModes > 10)
    ? '模态数须为 1 到 10 之间的整数。'
    : method === 'lag-correlation' && !lagSteps ? '请输入最多 13 个互不重复的整数滞后步数（-120 到 120）。'
      : pattern ? baseline.error : null

  const draft = useMemo<SpatialAnalysisRequest | null>(() => {
    if (!input || !datasetId || !targetValid || !selectedVariable || optionsError || phase !== 'idle' || isDeleting
      || !isNumericDtype(selectedVariable.dtype)) return null
    const selection = withReduction(input, selectedVariable, pattern)
    if (!selection) return null
    const body: SpatialAnalysisRequest = { method, selection, significance_level: alpha }
    if (method === 'eof') Object.assign(body, { modes: parsedModes, latitude_weighted: weighted })
    if (method === 'lag-correlation' && lagSteps) body.lags = lagSteps
    if (paired) {
      if (!referenceId || !referenceMapping || !referenceVariable) return null
      const roles = pattern ? PATTERN_ROLES : SERIES_ROLES
      const mapped = Object.values(referenceMapping).filter(Boolean)
      if (!roles.every((role) => referenceMapping[role]) || new Set(mapped).size !== mapped.length) return null
      const other: SelectionRequest = { variable: referenceVariable.name, dimensions: referenceMapping }
      if (pattern && baseline.value) {
        if (!referenceMapping.time) return null
        other.time_range = baseline.value
      }
      const referenceSelection = withReduction(other, referenceVariable, pattern)
      if (!referenceSelection) return null
      body.reference = { dataset_id: referenceId, selection: referenceSelection }
    }
    return body
  }, [input, datasetId, targetValid, selectedVariable, optionsError, phase, isDeleting, pattern, method, alpha,
    parsedModes, weighted, lagSteps, paired, referenceId, referenceMapping, referenceVariable, baseline.value])
  const query = useAbortableQuery(datasetId, submission?.body === draft ? submission : null, getAnalysis)

  if (!dataset) return <EmptyState title="请先选择目标数据集" />
  const selectionError = !selectedVariable ? null : !input ? selectionResult.errors[0]
    : !targetValid ? `请在侧边栏映射目标变量的${pattern ? '纬度和经度' : '时间、纬度和经度'}维度。`
      : !isNumericDtype(selectedVariable.dtype) ? '空间分析需要实数变量。'
        : !withReduction(input, selectedVariable, pattern) ? '请为有时间维度的目标场映射时间轴。' : null
  const referenceAxes = referenceMapping ? Object.values(referenceMapping).filter(Boolean) : []
  const referenceError = new Set(referenceAxes).size !== referenceAxes.length
    ? '参考变量的各维度角色必须使用不同的维度。'
    : pattern && referenceVariable && referenceMapping
      && (!referenceMapping.lat || !referenceMapping.lon || (!referenceMapping.time
        && (varyingDimensions(referenceVariable).length > 2 || baseline.value)))
      ? '请为参考场指定经纬度，以及参考时段所用的时间轴。' : null

  function changeReference(datasetValue: string) {
    setReferenceDataset(datasetValue)
    setReferenceName('')
    setOverrides({})
    setReferenceStart('')
    setReferenceEnd('')
  }

  const referenceDatasetField = (
    <label className={styles.field}>
      参考数据集
      <select value={referenceId} onChange={(event) => changeReference(event.target.value)}>
        <option value={datasetId}>当前数据集（{dataset.filename}）</option>
        {datasets.filter((item) => item.dataset_id !== datasetId).map((item) => (
          <option key={item.dataset_id} value={item.dataset_id}>{item.filename}</option>
        ))}
      </select>
    </label>
  )

  const referenceSeriesField = (
    <label className={styles.field}>
      {pattern ? '参考空间场' : '参考时间序列'}
      <select
        value={referenceVariable?.name ?? ''}
        disabled={metadataQuery.loading || candidates.length === 0}
        onChange={(event) => {
          setReferenceDataset(referenceId ?? '')
          setReferenceName(event.target.value)
          setOverrides({})
          setReferenceStart('')
          setReferenceEnd('')
        }}
      >
        {!singleReference && (
          <option value="">
            {metadataQuery.loading
              ? '正在读取变量…'
              : candidates.length === 0
                ? (pattern ? '无可用的参考空间场' : '无可用的参考时间序列')
                : '请选择变量'}
          </option>
        )}
        {candidates.map(({ name }) => <option value={name} key={name}>{name}</option>)}
      </select>
    </label>
  )

  const referenceRoleFields = referenceVariable && referenceMapping
    ? (pattern ? FIELD_ROLES : SERIES_ROLES).map((role: RoleKey) => (
      <label className={styles.field} key={role}>
        参考{ROLE_LABELS[role]}
        <select value={referenceMapping[role] ?? ''} onChange={(event) => setOverrides({
          ...overrides, [role]: event.target.value || null,
        })}>
          {pattern && <option value="">未映射</option>}
          {referenceVariable.dimensions.map((dim) => <option value={dim} key={dim}>{dim}</option>)}
        </select>
      </label>
    ))
    : null

  const referenceTimeRangeFields = pattern && referenceMapping?.time ? (
    <>
      <label className={styles.field}>参考时段起始<input value={referenceStart} onChange={(e) => setReferenceStart(e.target.value)} /></label>
      <label className={styles.field}>参考时段结束<input value={referenceEnd} onChange={(e) => setReferenceEnd(e.target.value)} /></label>
    </>
  ) : null

  return (
    <div className={styles.analysis}>
      <form className={styles.form} onSubmit={(event) => {
        event.preventDefault()
        if (draft && !query.loading) setSubmission({ body: draft })
      }}>
        <div className={styles.source}>
          <strong>{selectedVariable?.name ?? '请在侧边栏选择目标空间场'}</strong><span>{dataset.filename}</span>
        </div>
        <div className={styles.controls}>
          {methods.length > 1 && (
            <label className={styles.field}>
              方法
              <select value={method} onChange={(event) => setMethod(event.target.value as SpatialAnalysisMethod)}>
                {methods.map(([key, label]) => <option key={key} value={key}>{label}</option>)}
              </select>
            </label>
          )}
          {method === 'eof' && (
            <>
              <label className={styles.field}>
                模态数
                <input type="number" min={1} max={10} step={1} value={modes} onChange={(event) => setModes(event.target.value)} />
              </label>
              <label className={styles.check}>
                <input type="checkbox" checked={weighted} onChange={(event) => setWeighted(event.target.checked)} />
                纬度面积加权
              </label>
            </>
          )}
          {method === 'lag-correlation' && (
            <label className={styles.field}>
              滞后步数（逗号分隔）
              <input value={lags} onChange={(event) => setLags(event.target.value)} />
            </label>
          )}
          {(method === 'trend' || view === 'spatial-regression' || view === 'spatial-correlation') && (
            <label className={styles.field}>
              显著性水平
              <select value={alpha} onChange={(event) => setAlpha(Number(event.target.value))}>
                {[0.01, 0.05, 0.1].map((value) => <option key={value} value={value}>{value}</option>)}
              </select>
            </label>
          )}
          {inlineReference && (
            <div className={styles.referenceControls}>
              {referenceDatasetField}
              {referenceSeriesField}
              {referenceRoleFields}
            </div>
          )}
          <AppButton size="small" variant="primary" htmlType="submit" disabled={!draft || query.loading} loading={query.loading}>
            运行分析
          </AppButton>
        </div>
        {method === 'lag-correlation' && <p className={styles.hint}>正滞后比较当前空间场与更早的参考序列值。</p>}
        {paired && !inlineReference && (
          <div className={styles.controls}>
            {referenceDatasetField}
            {referenceSeriesField}
            {referenceRoleFields}
            {referenceTimeRangeFields}
          </div>
        )}
      </form>
      {(selectionError || optionsError || referenceError) && <RequestError message={selectionError ?? optionsError ?? referenceError ?? ''} />}
      {metadataQuery.loading && <RequestLoading label="正在读取参考数据集…" />}
      {metadataQuery.error && <RequestError {...metadataQuery.error} onRetry={metadataQuery.reload} />}
      {query.loading && <RequestLoading label="正在运行空间分析…" />}
      {query.error && <RequestError {...query.error} onRetry={query.reload} />}
      {query.data && <SpatialAnalysisResult key={query.data.cache_key} result={query.data} />}
    </div>
  )
}

function getAnalysis(datasetId: string, { body }: { body: SpatialAnalysisRequest }, signal: AbortSignal) {
  return getSpatialAnalysis(datasetId, body, signal)
}
