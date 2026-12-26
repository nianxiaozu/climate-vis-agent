import { useMemo, useState } from 'react'

import { getPeriod, getPowerSpectrum, getWavelet } from '../../../api/client'
import type {
  ConfidenceLevel, PeriodMethod, PeriodRequest, PeriodResponse, PowerSpectrumRequest, PowerSpectrumResponse,
  SpectrumMethod, WaveletMother, WaveletRequest, WaveletResponse, WaveletSigtest,
} from '../../../api/types'
import { AppButton } from '../../../components/common/AppButton'
import { EmptyState } from '../../../components/common/EmptyState'
import type { TimeSeriesView } from '../../registry'
import { useDatasetSession } from '../DatasetSessionContext'
import { varyingDimensions } from '../dimensionMapping'
import { useAbortableQuery } from '../useAbortableQuery'
import { isNumericDtype } from '../variableData'
import { useWorkspaceAnalysis } from '../WorkspaceAnalysisContext'
import { RequestError, RequestLoading } from '../WorkspaceRequestFeedback'
import { PeriodResult, PowerSpectrumResult, WaveletResult } from './AnalysisResults'
import styles from './timeseries.module.css'

type Draft =
  | { view: 'power-spectrum'; body: PowerSpectrumRequest }
  | { view: 'wavelet'; body: WaveletRequest }
  | { view: 'period'; body: PeriodRequest }

type Result =
  | { view: 'power-spectrum'; data: PowerSpectrumResponse }
  | { view: 'wavelet'; data: WaveletResponse }
  | { view: 'period'; data: PeriodResponse }

async function loadAnalysis(datasetId: string, { draft }: { draft: Draft }, signal: AbortSignal): Promise<Result> {
  switch (draft.view) {
    case 'power-spectrum': return { view: draft.view, data: await getPowerSpectrum(datasetId, draft.body, signal) }
    case 'wavelet': return { view: draft.view, data: await getWavelet(datasetId, draft.body, signal) }
    case 'period': return { view: draft.view, data: await getPeriod(datasetId, draft.body, signal) }
  }
}

function SelectField<T extends string | number>({ label, value, options, onChange }: {
  label: string
  value: T
  options: readonly (readonly [T, string])[]
  onChange: (value: T) => void
}) {
  return (
    <label className={styles.field}>
      <span>{label}</span>
      <select value={value} onChange={(event) => {
        const option = options.find(([key]) => String(key) === event.target.value)
        if (option) onChange(option[0])
      }}>
        {options.map(([key, text]) => <option key={key} value={key}>{text}</option>)}
      </select>
    </label>
  )
}

function NumberField({ label, value, onChange, placeholder, step = 'any' }: {
  label: string
  value: string
  onChange: (value: string) => void
  placeholder?: string
  step?: number | 'any'
}) {
  return (
    <label className={styles.field}>
      <span>{label}</span>
      <input type="number" value={value} step={step} placeholder={placeholder}
        onChange={(event) => onChange(event.target.value)} />
    </label>
  )
}

const SPECTRUM_METHODS = [['periodogram', '周期图'], ['redfit', 'REDFIT']] as const
const MOTHERS = [['morlet', 'Morlet'], ['paul', 'Paul'], ['dog', 'DOG']] as const
const DEFAULT_GLOBAL_SIGTEST = 'time-average test'
const GLOBAL_SIGTESTS = [
  ['regular chi-square test', '常规卡方检验'],
  [DEFAULT_GLOBAL_SIGTEST, '时间平均检验'],
] as const
const PERIOD_METHODS = [['spectral_peak', '谱峰'], ['autocorrelation', '自相关峰']] as const
const MISSING_POLICIES = [['error', '遇到缺测时报错'], ['linear', '线性插值']] as const
const REDFIT_MISSING_POLICIES = [...MISSING_POLICIES, ['drop', '丢弃缺测点']] as const
const LEVELS = [[0.9, '90%'], [0.95, '95%'], [0.99, '99%']] as const
const REDUCTIONS = [['mean', '等权平均'], ['pointwise', '逐点计算']] as const

export function TimeSeriesAnalysisView({ view }: { view: TimeSeriesView }) {
  const { dataset, phase, isDeleting } = useDatasetSession()
  const { selectedVariable, selectionResult: { selection, errors } } = useWorkspaceAnalysis()
  const [spectrumMethod, setSpectrumMethod] = useState<SpectrumMethod>('periodogram')
  const [periodMethod, setPeriodMethod] = useState<PeriodMethod>('spectral_peak')
  const [reduction, setReduction] = useState<'mean' | 'pointwise'>('mean')
  const [missing, setMissing] = useState<NonNullable<PowerSpectrumRequest['missing']>>('error')
  const [level, setLevel] = useState<ConfidenceLevel>(0.95)
  const [waveletMother, setWaveletMother] = useState<WaveletMother>('morlet')
  const [waveletGlobalSigtest, setWaveletGlobalSigtest] = useState<WaveletSigtest>(DEFAULT_GLOBAL_SIGTEST)
  const [waveletDj, setWaveletDj] = useState('0.25')
  const [waveletPad, setWaveletPad] = useState('1.0')
  const [waveletPeriodMin, setWaveletPeriodMin] = useState('')
  const [waveletPeriodMax, setWaveletPeriodMax] = useState('')
  const [submission, setSubmission] = useState<{ draft: Draft } | null>(null)

  const datasetId = dataset?.dataset_id
  const timeDim = selection?.dimensions.time
  const numeric = selectedVariable !== null && isNumericDtype(selectedVariable.dtype)
  const ready = phase === 'idle' && !isDeleting
  const otherDims = useMemo(() => selectedVariable && timeDim
    ? varyingDimensions(selectedVariable).filter((dim) => dim !== timeDim)
    : [], [selectedVariable, timeDim])
  const redfit = view === 'power-spectrum' && spectrumMethod === 'redfit'
  const reductionSelectable = view === 'power-spectrum' && !redfit && otherDims.length > 0
  const averaging = !(reductionSelectable && reduction === 'pointwise')

  const waveletPeriodRange = useMemo<{ range: [number, number] | null; error: string | null }>(() => {
    const minText = waveletPeriodMin.trim()
    const maxText = waveletPeriodMax.trim()
    if (!minText && !maxText) return { range: null, error: null }
    if (!minText || !maxText) return { range: null, error: '周期范围需要同时填写下限与上限。' }
    const min = Number(minText)
    const max = Number(maxText)
    if (!Number.isSafeInteger(min) || !Number.isSafeInteger(max)) {
      return { range: null, error: '周期范围的下限与上限必须为整数。' }
    }
    if (min <= 0 || max <= 0) return { range: null, error: '周期范围必须为正数。' }
    if (min >= max) return { range: null, error: '周期范围的下限必须小于上限。' }
    return { range: [min, max], error: null }
  }, [waveletPeriodMin, waveletPeriodMax])

  const waveletParamError = useMemo(() => {
    if (waveletPeriodRange.error) return waveletPeriodRange.error
    const dj = Number(waveletDj)
    const pad = Number(waveletPad)
    if (!Number.isFinite(dj) || dj <= 0) return '对数尺度间距 dj 必须是正数。'
    if (!waveletPad.trim() || !Number.isFinite(pad) || pad < 0) return '填充因子 pad 必须是非负数。'
    return null
  }, [waveletPeriodRange.error, waveletDj, waveletPad])

  const draft = useMemo<Draft | null>(() => {
    if (!ready || !datasetId || !selection || !timeDim || !numeric) return null
    if (view === 'wavelet' && waveletParamError) return null
    const input = averaging && otherDims.length ? { ...selection, reduce_dims: otherDims } : selection
    const regularMissing = missing === 'drop' ? 'error' : missing
    switch (view) {
      case 'power-spectrum':
        return { view, body: redfit
          ? { selection: input, method: spectrumMethod, missing, significance_level: level }
          : { selection: input, method: spectrumMethod, missing: regularMissing } }
      case 'wavelet':
        return { view, body: {
          selection: input,
          missing: regularMissing,
          significance_level: level,
          mother: waveletMother,
          ...(waveletGlobalSigtest !== DEFAULT_GLOBAL_SIGTEST && { sigtest_global: waveletGlobalSigtest }),
          dj: Number(waveletDj),
          pad: Number(waveletPad),
          period_range: waveletPeriodRange.range,
        } }
      case 'period':
        return { view, body: { selection: input, method: periodMethod, missing: regularMissing, significance_level: level } }
    }
  }, [ready, datasetId, selection, timeDim, numeric, averaging, otherDims, missing, view, redfit, spectrumMethod, periodMethod, level, waveletParamError, waveletMother, waveletGlobalSigtest, waveletDj, waveletPad, waveletPeriodRange.range])
  // 输入变化时立即使旧请求失效，包括切换回来后尚未重新提交的情况。
  const query = useAbortableQuery(datasetId, submission?.draft === draft ? submission : null, loadAnalysis)

  if (!dataset || !selectedVariable) {
    return <EmptyState title={dataset ? '请先选择数据变量' : '请先选择数据集'} />
  }
  const timeRange = selection?.time_range
  const selectionError = !selection ? errors.join(' ')
    : !timeDim ? '请在侧边栏的「维度角色映射」中指定时间维度。'
    : !numeric ? '时序分析需要实数变量。' : null

  return (
    <div className={styles.analysis}>
      <form className={styles.form} onSubmit={(event) => {
        event.preventDefault()
        if (draft && !query.loading) setSubmission({ draft })
      }}>
        <div className={styles.source}>
          <strong>{selectedVariable.name}</strong>
          <span>{dataset.filename}</span>
          {selection && <span>{timeRange ? `${timeRange[0]} – ${timeRange[1]}` : '全时段'}</span>}
        </div>
        <div className={styles.controls}>
          {view === 'power-spectrum' && (
            <SelectField label="功率谱方法" value={spectrumMethod} options={SPECTRUM_METHODS}
              onChange={(value) => {
                setSpectrumMethod(value)
                if (value !== 'redfit' && missing === 'drop') setMissing('error')
              }} />
          )}
          {view === 'period' && <SelectField label="周期识别方法" value={periodMethod} options={PERIOD_METHODS} onChange={setPeriodMethod} />}
          {reductionSelectable && <SelectField label="序列处理" value={reduction} options={REDUCTIONS} onChange={setReduction} />}
          <SelectField label="缺测处理" value={missing} options={redfit ? REDFIT_MISSING_POLICIES : MISSING_POLICIES} onChange={setMissing} />
          {view === 'wavelet' && (
            <>
              <SelectField label="母小波" value={waveletMother} options={MOTHERS} onChange={setWaveletMother} />
              <SelectField label="全局谱显著性检验" value={waveletGlobalSigtest} options={GLOBAL_SIGTESTS} onChange={setWaveletGlobalSigtest} />
              <NumberField label="对数尺度间距 dj" value={waveletDj} onChange={setWaveletDj} />
              <NumberField label="填充因子 pad" value={waveletPad} onChange={setWaveletPad} />
              <NumberField label="周期下限" value={waveletPeriodMin} onChange={setWaveletPeriodMin} placeholder="自动" step={1} />
              <NumberField label="周期上限" value={waveletPeriodMax} onChange={setWaveletPeriodMax} placeholder="自动" step={1} />
            </>
          )}
          {(view !== 'power-spectrum' || redfit) && (
            <SelectField label="置信水平" value={level} options={LEVELS} onChange={setLevel} />
          )}
          <AppButton variant="primary" htmlType="submit" aria-label="运行分析" disabled={!draft || query.loading} loading={query.loading} size="small">
            运行分析
          </AppButton>
        </div>
        {averaging && otherDims.length > 0 && <p className={styles.hint}>等权平均维度 {otherDims.join('、')}</p>}
      </form>
      {selectionError && <RequestError message={selectionError} />}
      {view === 'wavelet' && waveletParamError && <RequestError message={waveletParamError} />}
      {query.loading && <RequestLoading label="正在运行时序分析…" />}
      {query.error && <RequestError {...query.error} onRetry={query.reload} />}
      {query.data?.view === 'power-spectrum' && <PowerSpectrumResult result={query.data.data} />}
      {query.data?.view === 'wavelet' && <WaveletResult result={query.data.data} />}
      {query.data?.view === 'period' && <PeriodResult result={query.data.data} />}
    </div>
  )
}
