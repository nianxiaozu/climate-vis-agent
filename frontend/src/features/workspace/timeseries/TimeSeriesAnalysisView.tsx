import { useMemo, useState } from 'react'

import { getEmd, getPeriod, getPowerSpectrum, getSummary, getWavelet } from '../../../api/client'
import type {
  ConfidenceLevel, EmdMethod, EmdRequest, EmdResponse, EmdSpline, EmdTimeStep,
  PeriodRequest, PeriodResponse, PowerSpectrumRequest, PowerSpectrumResponse,
  SpectrumMethod, SpectrumWindow, SummaryRequest, SummaryResponse,
  WaveletMother, WaveletRequest, WaveletResponse, WaveletSigtest,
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
import { EmdResult, PeriodResult, PowerSpectrumResult, SummaryResult, WaveletResult } from './AnalysisResults'
import styles from './timeseries.module.css'

type Draft =
  | { view: 'summary'; body: SummaryRequest }
  | { view: 'power-spectrum'; body: PowerSpectrumRequest }
  | { view: 'wavelet'; body: WaveletRequest }
  | { view: 'emd'; body: EmdRequest }
  | { view: 'period'; body: PeriodRequest }

type Result =
  | { view: 'summary'; data: SummaryResponse }
  | { view: 'power-spectrum'; data: PowerSpectrumResponse; periodRange: [number, number] | null }
  | { view: 'wavelet'; data: WaveletResponse; periodRange: [number, number] | null }
  | { view: 'emd'; data: EmdResponse }
  | { view: 'period'; data: PeriodResponse }

async function loadAnalysis(datasetId: string, { draft }: { draft: Draft }, signal: AbortSignal): Promise<Result> {
  switch (draft.view) {
    case 'summary': return { view: draft.view, data: await getSummary(datasetId, draft.body, signal) }
    case 'power-spectrum': return {
      view: draft.view, data: await getPowerSpectrum(datasetId, draft.body, signal), periodRange: draft.body.period_range ?? null,
    }
    case 'wavelet': return {
      view: draft.view, data: await getWavelet(datasetId, draft.body, signal), periodRange: draft.body.period_range ?? null,
    }
    case 'emd': return { view: draft.view, data: await getEmd(datasetId, draft.body, signal) }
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

function readPeriodRange(minText: string, maxText: string): { range: [number, number] | null; error: string | null } {
  if (!minText && !maxText) return { range: null, error: null }
  const min = Number(minText), max = Number(maxText)
  if (!Number.isFinite(min) || !Number.isFinite(max) || !(0 < min && min < max)) {
    return { range: null, error: '请同时填写正数周期下限和上限，且下限须小于上限。' }
  }
  return { range: [min, max], error: null }
}

const SPECTRUM_METHODS = [['periodogram', '周期图'], ['redfit', 'REDFIT']] as const
const SPECTRUM_TESTS = [['chi2', '卡方检验'], ['mc', '蒙特卡洛检验']] as const
const WINDOWS = [
  ['rectangular', '矩形窗'], ['welch', 'Welch 窗'], ['hanning', 'Hann 窗'],
  ['triangular', '三角窗'], ['blackmanharris', 'Blackman–Harris 窗'],
] as const
const MOTHERS = [['morlet', 'Morlet'], ['paul', 'Paul'], ['dog', 'DOG']] as const
const DEFAULT_GLOBAL_SIGTEST = 'time-average test'
const GLOBAL_SIGTESTS = [
  ['regular chi-square test', '常规卡方检验'],
  [DEFAULT_GLOBAL_SIGTEST, '时间平均检验'],
] as const
const MISSING_POLICIES = [['error', '遇到缺测时报错'], ['linear', '线性插值']] as const
const REDFIT_MISSING_POLICIES = [...MISSING_POLICIES, ['drop', '丢弃缺测点']] as const
const LEVELS = [[0.9, '90%'], [0.95, '95%'], [0.99, '99%']] as const
const REDUCTIONS = [['mean', '等权平均'], ['pointwise', '逐点计算']] as const
const EMD_METHODS = [['emd', 'EMD'], ['eemd', 'EEMD']] as const
const EMD_TIME_STEPS = [
  ['Y', 'Y（年）'], ['M', 'M（月）'], ['W', 'W（周）'], ['D', 'D（日）'],
  ['h', 'h（小时）'], ['m', 'm（分钟）'], ['s', 's（秒）'],
  ['ms', 'ms（毫秒）'], ['us', 'us（微秒）'], ['ns', 'ns（纳秒）'],
] as const
const EMD_SPLINES = ([
  'cubic', 'akima', 'pchip', 'cubic_hermite', 'slinear', 'quadratic', 'linear',
] as const).map((kind) => [kind, kind] as const)

interface EmdForm {
  method: EmdMethod
  timeStep: EmdTimeStep
  spline: EmdSpline
  maxImf: string
  trials: string
  separateTrends: boolean
  noiseWidth: string
  noiseSeed: string
}

const DEFAULT_EMD_FORM: EmdForm = {
  method: 'emd', timeStep: 'Y', spline: 'cubic', maxImf: '', trials: '200',
  separateTrends: false, noiseWidth: '', noiseSeed: '',
}

function readEmdOptions(form: EmdForm): { options?: Omit<EmdRequest, 'selection' | 'missing'>; error?: string } {
  const maxImf = form.maxImf.trim() ? Number(form.maxImf) : -1
  if (!Number.isSafeInteger(maxImf) || (maxImf !== -1 && maxImf < 1)) {
    return { error: '最大 IMF 数必须是正整数，留空或填 -1 表示全部。' }
  }
  const options = { method: form.method, time_step: form.timeStep, spline_kind: form.spline, max_imf: maxImf }
  if (form.method === 'emd') return { options }

  const trials = Number(form.trials)
  const noiseWidth = form.noiseWidth.trim() ? Number(form.noiseWidth) : null
  const noiseSeed = form.noiseSeed.trim() ? Number(form.noiseSeed) : null
  if (!Number.isSafeInteger(trials) || trials < 1) return { error: '分解次数必须是正整数。' }
  if (noiseWidth !== null && (!Number.isFinite(noiseWidth) || noiseWidth < 0)) {
    return { error: '噪声宽度必须是非负数。' }
  }
  if (noiseSeed !== null && (!Number.isSafeInteger(noiseSeed) || noiseSeed < 0 || noiseSeed > 4294967295)) {
    return { error: '噪声种子必须是 0 到 4294967295 之间的整数。' }
  }
  return { options: {
    ...options, trials, separate_trends: form.separateTrends, noise_width: noiseWidth, noise_seed: noiseSeed,
  } }
}

function readSummaryOptions(binsText: string, quantilesText: string) {
  const bins = Number(binsText)
  if (!Number.isInteger(bins) || bins < 2 || bins > 200) {
    return { error: '直方图分箱数必须为 2 到 200 之间的整数。' }
  }
  const entries = quantilesText.trim() ? quantilesText.split(/[,，]/).map((entry) => entry.trim()) : []
  const quantiles = entries.map(Number)
  if (quantiles.length > 9 || entries.some((entry) => !entry)
    || quantiles.some((value) => !Number.isFinite(value) || value < 0 || value > 1)) {
    return { error: '请用逗号分隔 0 到 1 之间的分位数，最多填写 9 个。' }
  }
  return { options: { bins, quantiles } }
}

export function TimeSeriesAnalysisView({ view }: { view: TimeSeriesView }) {
  const { dataset, phase, isDeleting } = useDatasetSession()
  const { selectedVariable, selectionResult: { selection, errors } } = useWorkspaceAnalysis()
  const [spectrumMethod, setSpectrumMethod] = useState<SpectrumMethod>('periodogram')
  const [spectrumTest, setSpectrumTest] = useState<'chi2' | 'mc'>('chi2')
  const [nsim, setNsim] = useState('1000')
  const [ofac, setOfac] = useState('1')
  const [n50, setN50] = useState('1')
  const [iwin, setIwin] = useState<SpectrumWindow>('rectangular')
  const [spectrumMin, setSpectrumMin] = useState('')
  const [spectrumMax, setSpectrumMax] = useState('')
  const [targetPeriodMin, setTargetPeriodMin] = useState('')
  const [targetPeriodMax, setTargetPeriodMax] = useState('')
  const [reduction, setReduction] = useState<'mean' | 'pointwise'>('mean')
  const [missing, setMissing] = useState<NonNullable<PowerSpectrumRequest['missing']>>('error')
  const [level, setLevel] = useState<ConfidenceLevel>(0.95)
  const [waveletMother, setWaveletMother] = useState<WaveletMother>('morlet')
  const [waveletGlobalSigtest, setWaveletGlobalSigtest] = useState<WaveletSigtest>(DEFAULT_GLOBAL_SIGTEST)
  const [waveletDj, setWaveletDj] = useState('0.25')
  const [waveletPad, setWaveletPad] = useState('1.0')
  const [waveletPeriodMin, setWaveletPeriodMin] = useState('')
  const [waveletPeriodMax, setWaveletPeriodMax] = useState('')
  const [emdForm, setEmdForm] = useState(DEFAULT_EMD_FORM)
  const [histogramBins, setHistogramBins] = useState('20')
  const [quantiles, setQuantiles] = useState('0.05, 0.25, 0.5, 0.75, 0.95')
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
  const usesSimulations = spectrumTest === 'mc' || redfit
  const emdParams = useMemo(() => readEmdOptions(emdForm), [emdForm])
  const summaryParams = useMemo(() => readSummaryOptions(histogramBins, quantiles), [histogramBins, quantiles])
  const spectrumParams = useMemo(() => {
    const simulations = usesSimulations ? Number(nsim) : 1000
    if (!Number.isSafeInteger(simulations) || simulations < 1) {
      return { error: '模拟次数必须为正整数。' }
    }
    if (!Number.isFinite(Number(ofac)) || Number(ofac) < 1) return { error: '过采样因子必须大于或等于 1。' }
    if (!Number.isSafeInteger(Number(n50)) || Number(n50) < 1) return { error: '分段数量必须为正整数。' }
    const { range, error } = readPeriodRange(spectrumMin, spectrumMax)
    if (error) return { error }
    return { options: { mctest: spectrumTest === 'mc', nsim: simulations, ofac: Number(ofac), n50: Number(n50), iwin, period_range: range } }
  }, [spectrumTest, nsim, ofac, n50, iwin, spectrumMin, spectrumMax, usesSimulations])

  const targetPeriodRange = useMemo(() => readPeriodRange(targetPeriodMin, targetPeriodMax), [targetPeriodMin, targetPeriodMax])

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
      case 'summary':
        if (!summaryParams.options) return null
        return { view, body: { selection: input, ...summaryParams.options } }
      case 'power-spectrum':
        if (!spectrumParams.options) return null
        return { view, body: { selection: input, method: spectrumMethod, missing: redfit ? missing : regularMissing, ...spectrumParams.options } }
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
      case 'emd':
        if (!emdParams.options) return null
        return { view, body: { selection: input, missing: regularMissing, ...emdParams.options } }
      case 'period':
        if (targetPeriodRange.error) return null
        return { view, body: {
          selection: input, method: 'both', period_range: targetPeriodRange.range,
          missing: regularMissing, significance_level: level,
        } }
    }
  }, [ready, datasetId, selection, timeDim, numeric, averaging, otherDims, missing, view, redfit, summaryParams, spectrumMethod, spectrumParams, targetPeriodRange, level, waveletParamError, waveletMother, waveletGlobalSigtest, waveletDj, waveletPad, waveletPeriodRange.range, emdParams])
  // 输入变化时立即使旧请求失效，包括切换回来后尚未重新提交的情况。
  const query = useAbortableQuery(datasetId, submission?.draft === draft ? submission : null, loadAnalysis)

  if (!dataset || !selectedVariable) {
    return <EmptyState title={dataset ? '请先选择数据变量' : '请先选择数据集'} />
  }
  const timeRange = selection?.time_range
  const runLabel = view === 'period' ? '执行分析' : '运行分析'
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
          {view === 'emd' && (
            <SelectField label="分解方法" value={emdForm.method} options={EMD_METHODS} onChange={(method) => setEmdForm({ ...emdForm, method })} />
          )}
          {view === 'power-spectrum' && (
            <SelectField label="功率谱方法" value={spectrumMethod} options={SPECTRUM_METHODS}
              onChange={(value) => {
                setSpectrumMethod(value)
                if (value !== 'redfit' && missing === 'drop') setMissing('error')
              }} />
          )}
          {reductionSelectable && <SelectField label="序列处理" value={reduction} options={REDUCTIONS} onChange={setReduction} />}
          {view !== 'summary' && (
            <SelectField label="缺测处理" value={missing} options={redfit ? REDFIT_MISSING_POLICIES : MISSING_POLICIES} onChange={setMissing} />
          )}
          {view === 'summary' && (
            <>
              <NumberField label="直方图分箱数" value={histogramBins} onChange={setHistogramBins} step={1} />
              <label className={styles.field}>
                <span>分位数（0–1，逗号分隔）</span>
                <input value={quantiles} placeholder="留空可省略分位数" onChange={(event) => setQuantiles(event.target.value)} />
              </label>
            </>
          )}
          {view === 'period' && (
            <>
              <NumberField label="目标周期下限" value={targetPeriodMin} onChange={setTargetPeriodMin} placeholder="自动" />
              <NumberField label="目标周期上限" value={targetPeriodMax} onChange={setTargetPeriodMax} placeholder="自动" />
            </>
          )}
          {view === 'power-spectrum' && (
            <>
              <SelectField label="显著性检验" value={spectrumTest} options={SPECTRUM_TESTS} onChange={setSpectrumTest} />
              {usesSimulations && <NumberField label="模拟次数 nsim" value={nsim} onChange={setNsim} step={1} />}
              <NumberField label="频率过采样因子 ofac" value={ofac} onChange={setOfac} />
              <NumberField label="50% 重叠分段数 n50" value={n50} onChange={setN50} step={1} />
              <SelectField label="窗函数 iwin" value={iwin} options={WINDOWS} onChange={setIwin} />
              <NumberField label="周期下限" value={spectrumMin} onChange={setSpectrumMin} placeholder="自动" />
              <NumberField label="周期上限" value={spectrumMax} onChange={setSpectrumMax} placeholder="自动" />
            </>
          )}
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
          {view === 'emd' && (
            <>
              <SelectField label="时间单位 time_step" value={emdForm.timeStep} options={EMD_TIME_STEPS} onChange={(timeStep) => setEmdForm({ ...emdForm, timeStep })} />
              <SelectField label="样条插值 spline_kind" value={emdForm.spline} options={EMD_SPLINES} onChange={(spline) => setEmdForm({ ...emdForm, spline })} />
              <NumberField label="最大 IMF 数 max_imf" value={emdForm.maxImf} placeholder="全部" step={1} onChange={(maxImf) => setEmdForm({ ...emdForm, maxImf })} />
              {emdForm.method === 'eemd' && (
                <>
                  <NumberField label="分解次数 trials" value={emdForm.trials} step={1} onChange={(trials) => setEmdForm({ ...emdForm, trials })} />
                  <NumberField label="噪声宽度 noise_width" value={emdForm.noiseWidth} placeholder="自动计算" onChange={(noiseWidth) => setEmdForm({ ...emdForm, noiseWidth })} />
                  <NumberField label="噪声种子 noise_seed" value={emdForm.noiseSeed} placeholder="随机" step={1} onChange={(noiseSeed) => setEmdForm({ ...emdForm, noiseSeed })} />
                  <label className={styles.check}>
                    <input type="checkbox" checked={emdForm.separateTrends} onChange={(event) => setEmdForm({ ...emdForm, separateTrends: event.target.checked })} />
                    单独提取趋势 separate_trends
                  </label>
                </>
              )}
            </>
          )}
          {(view === 'wavelet' || view === 'period') && (
            <SelectField label="置信水平" value={level} options={LEVELS} onChange={setLevel} />
          )}
          <AppButton variant="primary" htmlType="submit" aria-label={runLabel} disabled={!draft || query.loading} loading={query.loading} size="small">
            {runLabel}
          </AppButton>
        </div>
        {averaging && otherDims.length > 0 && <p className={styles.hint}>等权平均维度 {otherDims.join('、')}</p>}
      </form>
      {selectionError && <RequestError message={selectionError} />}
      {view === 'summary' && summaryParams.error && <RequestError message={summaryParams.error} />}
      {view === 'power-spectrum' && spectrumParams.error && <RequestError message={spectrumParams.error} />}
      {view === 'period' && targetPeriodRange.error && <RequestError message={targetPeriodRange.error} />}
      {view === 'wavelet' && waveletParamError && <RequestError message={waveletParamError} />}
      {view === 'emd' && emdParams.error && <RequestError message={emdParams.error} />}
      {query.loading && <RequestLoading label="正在运行时序分析…" />}
      {query.error && <RequestError {...query.error} onRetry={query.reload} />}
      {query.data?.view === 'summary' && <SummaryResult result={query.data.data} />}
      {query.data?.view === 'power-spectrum' && <PowerSpectrumResult result={query.data.data} periodRange={query.data.periodRange} />}
      {query.data?.view === 'wavelet' && <WaveletResult result={query.data.data} periodRange={query.data.periodRange} />}
      {query.data?.view === 'emd' && <EmdResult result={query.data.data} />}
      {query.data?.view === 'period' && <PeriodResult result={query.data.data} />}
    </div>
  )
}
