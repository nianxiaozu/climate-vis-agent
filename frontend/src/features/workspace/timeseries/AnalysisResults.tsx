import { useMemo, useState } from 'react'

import type { EmdResponse, PeriodResponse, PowerSpectrumResponse, SummaryResponse, TimeSeriesAnalysisResponse, WaveletResponse } from '../../../api/types'
import { DataExportButton } from '../../../components/charts/ChartExport'
import type { ChartData } from '../../../components/charts/chartData'
import { EChartBox } from '../../../components/charts/EChartBox'
import { EmptyState } from '../../../components/common/EmptyState'
import { buildLineOption, formatNumberValue } from '../chartOptions'
import { ResultHeader } from '../WorkspaceRequestFeedback'
import workspaceStyles from '../workspace.module.css'
import { buildHistogramOption, buildSpectrumOption, buildVarianceContributionOption, buildWaveletOption, timeUnit, waveletPlotData, WAVELET_OUTLINE_COLOR, type PeriodScale } from './analysisCharts'
import { globalWaveletSpectrum, spectrumAtPosition, type SpectrumData, type SpectrumPeak } from './spectrumData'
import styles from './timeseries.module.css'

function AnalysisResultHeader({ title, result }: { title: string; result: TimeSeriesAnalysisResponse }) {
  const interval = result.sampling_interval === null
    ? '不规则采样'
    : `采样间隔 ${formatNumberValue(result.sampling_interval)} ${timeUnit(result.time_unit)}`
  const details = [result.variable, `${result.sample_count} 个样本`]
  if (result.sample_count > 1) details.push(interval)
  if (result.time_range) details.push(`实际分析时间范围 ${result.time_range.join(' – ')}`)
  return <ResultHeader title={title} meta={details.join(' · ')} />
}

function formatVarianceRatio(ratio: number | null) {
  return ratio === null ? '—' : `${formatNumberValue(ratio * 100, 2)}%`
}

export function EmdResult({ result }: { result: EmdResponse }) {
  const method = result.method.toUpperCase()
  const components = Object.entries(result.components).map(([name, values], index) => ({
    name,
    values,
    label: name === 'trend' ? '独立趋势' : `${result.method === 'emd' ? 'IMF' : 'eIMF'} ${index + 1}`,
    contribution: result.variance_contributions[name],
  }))
  const plots = [
    { name: 'input', label: '原序列', values: result.input, contribution: null },
    ...components,
  ]
  const varianceFields = [
    { name: 'original_ratio', values: components.map(({ contribution }) => contribution.original_ratio) },
    { name: 'normalized_ratio', values: components.map(({ contribution }) => contribution.normalized_ratio) },
  ]
  return (
    <div className={workspaceStyles.chartPanel}>
      <div className={styles.resultHeader}>
        <AnalysisResultHeader title={`${method} 分解结果`} result={result} />
        <div className={styles.resultActions}>
          <DataExportButton label={`${method} 分解结果`} data={{
            filename: `${result.variable}-${method}-分解`,
            axes: [
              { name: 'time', values: result.time, units: typeof result.time[0] === 'number' ? result.time_unit : null },
              ...(components.length ? [{ name: 'component', values: components.map(({ name }) => name) }] : []),
            ],
            fields: [
              ...plots.map(({ name, values }) => ({ name, values, units: result.unit, axes: [0] })),
              ...(components.length ? varianceFields.map((field) => ({ ...field, axes: [1], units: '1' })) : []),
            ],
            attributes: {
              source_variable: result.variable,
              method: result.method,
              ...(result.noise_width !== null && { noise_width: result.noise_width }),
            },
          }} />
        </div>
      </div>
      {result.noise_width !== null && <span className={styles.hint}>噪声宽度 {formatNumberValue(result.noise_width, 6)}</span>}
      {components.length === 0
        ? <span className={styles.hint}>所选序列没有可分解的分量。</span>
        : <section className={styles.componentPanel}>
            <EChartBox heading={<h4 className={styles.componentTitle}>方差贡献</h4>}
              ariaLabel="方差贡献柱状图" height={280} option={buildVarianceContributionOption(
              components.map(({ label, contribution }) => ({ label, normalizedRatio: contribution.normalized_ratio })),
            )} exportData={{
              filename: `${result.variable}-${method}-方差贡献`,
              axes: [{ name: 'component', values: components.map(({ name }) => name) }],
              fields: varianceFields,
            }} />
          </section>}
      {plots.map(({ name, label, values, contribution }) => (
        <article className={styles.componentPanel} key={name} aria-label={label}>
          <EChartBox heading={(
            <header>
              <h4 className={styles.componentTitle}>{label}</h4>
              {contribution && (
                <div className={styles.componentVariance}>
                  <span>原始方差占比 {formatVarianceRatio(contribution.original_ratio)}</span>
                  <span>归一化方差占比 {formatVarianceRatio(contribution.normalized_ratio)}</span>
                </div>
              )}
            </header>
          )} ariaLabel={label} height={220} option={buildLineOption({
            xValues: result.time, yValues: values, xName: '时间', seriesName: label, units: result.unit,
          })} exportData={{
            filename: `${result.variable}-${method}-${name}`,
            axes: [{ name: 'time', values: result.time }],
            fields: [{ name, values, units: result.unit }],
            attributes: { source_variable: result.variable, method },
          }} />
        </article>
      ))}
    </div>
  )
}

export function SummaryResult({ result }: { result: SummaryResponse }) {
  const option = useMemo(() => buildHistogramOption(result.histogram, result.unit), [result.histogram, result.unit])
  const quantiles = Object.entries(result.quantiles).sort(([left], [right]) => Number(left) - Number(right))
  const statistics = [
    ['总样本数', result.total_count.toLocaleString()],
    ['有效样本数', result.valid_count.toLocaleString()],
    ['缺测样本数', result.missing_count.toLocaleString()],
    ['均值', formatNumberValue(result.mean, 6)],
    ['样本标准差', formatNumberValue(result.std, 6)],
    ['样本方差', formatNumberValue(result.variance, 6)],
    ['最小值', formatNumberValue(result.minimum, 6)],
    ['最大值', formatNumberValue(result.maximum, 6)],
    ['极差', formatNumberValue(result.range, 6)],
    ['偏度', formatNumberValue(result.skewness, 6)],
    ['超额峰度', formatNumberValue(result.kurtosis, 6)],
  ]
  return (
    <div className={workspaceStyles.chartPanel}>
      <EChartBox heading={<AnalysisResultHeader title="描述统计结果" result={result} />}
        option={option} height={280} ariaLabel="样本分布直方图" exportData={{
        filename: `${result.variable}-直方图`,
        axes: [{ name: 'bin', values: result.histogram.counts.map((_, index) => index + 1) }],
        fields: [
          { name: 'lower_bound', values: result.histogram.edges.slice(0, -1), units: result.unit },
          { name: 'upper_bound', values: result.histogram.edges.slice(1), units: result.unit },
          { name: 'count', values: result.histogram.counts },
        ],
      }} />
      <div className={styles.periodTables}>
        <div className={styles.peakTableWrap}>
          <table className={styles.peakTable}>
            <caption>{result.unit ? `统计量（变量单位 ${result.unit}）` : '统计量'}</caption>
            <tbody>
              {statistics.map(([label, value]) => (
                <tr key={label}><th scope="row">{label}</th><td>{value}</td></tr>
              ))}
            </tbody>
          </table>
        </div>
        {quantiles.length > 0 && (
          <div className={styles.peakTableWrap}>
            <table className={styles.peakTable}>
              <caption>分位数</caption>
              <tbody>
                {quantiles.map(([label, value]) => (
                  <tr key={label}><th scope="row">{label}</th><td>{formatNumberValue(value, 6)}</td></tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  )
}

function spectrumExport(data: SpectrumData, result: TimeSeriesAnalysisResponse, label: string): ChartData {
  return {
    filename: `${result.variable}-${label}`,
    axes: [{ name: 'period', values: data.periods, units: result.time_unit }],
    fields: [
      { name: 'power', values: data.power },
      ...data.thresholds.map(({ level, values }) => ({ name: `significance_${level}`, values })),
    ],
    attributes: { source_variable: result.variable, period_min: data.range[0], period_max: data.range[1] },
  }
}

function PeriodScaleSelector({ scale, onChange }: { scale: PeriodScale; onChange: (value: PeriodScale) => void }) {
  return (
    <label className={styles.field}>
      <span>横坐标刻度</span>
      <select value={scale} onChange={event => onChange(event.target.value === 'log' ? 'log' : 'value')}>
        <option value="value">线性刻度</option>
        <option value="log">对数刻度</option>
      </select>
    </label>
  )
}

function SpectrumPeaksTable({ peaks, unit, powerLabel, levelLabel, minimumLevel }: {
  peaks: SpectrumPeak[]; unit: string; powerLabel: string; levelLabel: string; minimumLevel: string
}) {
  return (
    <div className={styles.peakTableWrap} role="region" aria-label="显著性峰值表格" tabIndex={0}>
      <table className={styles.peakTable}>
        <caption>显著性峰值</caption>
        <thead>
          <tr>
            <th scope="col">编号</th><th scope="col">周期（{timeUnit(unit)}）</th>
            <th scope="col">{powerLabel}</th><th scope="col">{levelLabel}</th><th scope="col">对应阈值</th>
          </tr>
        </thead>
        <tbody>
          {peaks.map((peak, index) => (
            <tr key={peak.period}>
              <th scope="row">{index + 1}</th><td>{formatNumberValue(peak.period, 6)}</td>
              <td>{formatNumberValue(peak.power, 6)}</td><td>{peak.level}%</td>
              <td>{formatNumberValue(peak.threshold, 6)}</td>
            </tr>
          ))}
          {!peaks.length && <tr><td colSpan={5}>所选周期范围内未检出达到 {minimumLevel}% 阈值的局部峰。</td></tr>}
        </tbody>
      </table>
    </div>
  )
}

export function PowerSpectrumResult({ result, periodRange }: { result: PowerSpectrumResponse; periodRange: [number, number] | null }) {
  const [positions, setPositions] = useState(() => new Map<string, number>())
  const [scale, setScale] = useState<PeriodScale>('value')
  const dimensions = result.dims.slice(0, -1)
  const data = useMemo(() => spectrumAtPosition(result, positions, periodRange), [result, positions, periodRange])
  const option = useMemo(() => data && buildSpectrumOption(data, result.time_unit, scale), [data, result.time_unit, scale])
  return (
    <div className={workspaceStyles.chartPanel}>
      <AnalysisResultHeader title={result.method === 'redfit' ? 'REDFIT 功率谱' : '周期图'} result={result} />
      {dimensions.length > 0 && (
        <div className={styles.controls}>
          {dimensions.map((dim) => (
            <label className={styles.field} key={dim}>
              <span>{dim}</span>
              <select value={positions.get(dim) ?? 0} onChange={(event) => {
                const position = Number(event.target.value)
                setPositions((previous) => new Map(previous).set(dim, position))
              }}>
                {(result.coordinates[dim] ?? []).map((value, index) => (
                  <option key={index} value={index}>{value == null ? `索引 ${index}` : String(value)}</option>
                ))}
              </select>
            </label>
          ))}
        </div>
      )}
      {data && option ? (
        <>
          <div className={styles.controls} aria-label="显著性阈值图例">
            <span className={styles.hint}>AR(1) {result.mctest ? '蒙特卡洛' : '卡方'}显著性阈值</span>
            {data.thresholds.map(({ level, color }) => (
              <span key={level} className={styles.legend}>
                <span className={styles.legendLine} style={{ color }} aria-hidden="true" />{level}%
              </span>
            ))}
          </div>
          <EChartBox option={option} height={370} ariaLabel="功率谱图" exportData={spectrumExport(data, result, '功率谱')} />
          <PeriodScaleSelector scale={scale} onChange={setScale} />
          <SpectrumPeaksTable peaks={data.peaks} unit={result.time_unit} powerLabel="功率谱密度"
            levelLabel="最高显著性水平" minimumLevel="90" />
        </>
      ) : <EmptyState compact title="该位置没有可绘制的功率" />}
    </div>
  )
}

function globalThresholdLabel(level: string) {
  return `全局显著性阈值（${level}%）`
}

export function WaveletResult({ result, periodRange }: { result: WaveletResponse; periodRange: [number, number] | null }) {
  const [significantOnly, setSignificantOnly] = useState(false)
  const [scale, setScale] = useState<PeriodScale>('value')
  const wavelet = useMemo(() => waveletPlotData(result, significantOnly), [result, significantOnly])
  const option = useMemo(() => buildWaveletOption(result, significantOnly, wavelet), [result, significantOnly, wavelet])
  const data = useMemo(() => globalWaveletSpectrum(result, periodRange), [result, periodRange])
  const globalOption = useMemo(() => data && buildSpectrumOption(data, result.time_unit, scale, '全局小波功率', globalThresholdLabel),
    [data, result.time_unit, scale])
  const threshold = data?.thresholds[0]
  const motherLabel = { morlet: 'Morlet', paul: 'Paul', dog: 'DOG' }[result.mother] ?? result.mother
  return (
    <div className={workspaceStyles.chartPanel}>
      <AnalysisResultHeader title={`${motherLabel} 小波功率`} result={result} />
      <div className={styles.controls}>
        <label className={styles.check}>
          <input type="checkbox" checked={significantOnly}
            onChange={(event) => setSignificantOnly(event.target.checked)} />
          仅显示影响锥内显著区（{result.significance_level * 100}%）
        </label>
        {option && (
          <>
            <span className={styles.legend}>
              <span className={styles.legendLine} aria-hidden="true" />影响锥（COI）
            </span>
            <span className={styles.legend}>
              <span className={`${styles.legendLine} ${styles.outlineLegend}`} style={{ color: WAVELET_OUTLINE_COLOR }} aria-hidden="true" />
              显著区边界（{result.significance_level * 100}%）
            </span>
          </>
        )}
      </div>
      {option ? <EChartBox option={option} height={420} ariaLabel="小波功率热力图与影响锥" exportData={{
        filename: `${result.variable}-小波功率`,
        axes: [{ name: 'period', values: result.period, units: result.time_unit }, { name: 'time', values: result.time }],
        fields: [
          { name: 'power', values: wavelet.values },
          { name: 'significance_ratio', values: result.significance },
          { name: 'significant', values: wavelet.mask },
          { name: 'coi', values: result.coi, units: result.time_unit, axes: [1] },
        ],
        attributes: { mother: result.mother, significance_level: result.significance_level },
      }} /> : (
        <EmptyState compact title={significantOnly ? '影响锥内没有达到阈值的功率' : '没有可绘制的小波功率'} />
      )}
      {data && globalOption && (
        <section className={styles.globalSpectrum} aria-label="全局小波谱">
          <div className={styles.controls}>
            <h3>全局小波谱</h3>
            {threshold ? (
              <span className={styles.legend}>
                <span className={styles.legendLine} style={{ color: threshold.color }} aria-hidden="true" />
                {globalThresholdLabel(threshold.level)}
              </span>
            ) : <span className={styles.hint}>当前响应未提供全局显著性阈值。</span>}
          </div>
          <EChartBox option={globalOption} height={280} ariaLabel="全局小波谱图" exportData={spectrumExport(data, result, '全局小波谱')} />
          <PeriodScaleSelector scale={scale} onChange={setScale} />
          {threshold && <SpectrumPeaksTable peaks={data.peaks} unit={result.time_unit} powerLabel="全局小波功率"
            levelLabel="置信水平" minimumLevel={threshold.level} />}
        </section>
      )}
    </div>
  )
}

const periodTables = [
  { method: 'spectral_peak', title: '功率谱峰值', statistic: '谱峰功率' },
  { method: 'autocorrelation', title: '自相关峰值', statistic: '自相关系数' },
] as const

export function PeriodResult({ result }: { result: PeriodResponse }) {
  const [min, max] = result.period_range
  const unit = timeUnit(result.time_unit)
  const confidence = Math.round(result.significance_level * 100)
  const tables = periodTables.filter(({ method }) => result.method === 'both' || result.method === method)
  return (
    <div className={workspaceStyles.chartPanel}>
      <AnalysisResultHeader title="周期识别结果" result={result} />
      <p className={styles.hint}>目标周期 {formatNumberValue(min, 6)} – {formatNumberValue(max, 6)} {unit} · 置信水平 {confidence}%</p>
      {result.period !== null && result.significance && (
        <p className={styles.periodFinding}>
          <strong>最强候选周期 {formatNumberValue(result.period, 6)} {unit}</strong>
          <span>p 值 {formatNumberValue(result.significance.p_value, 6)}</span>
          <span data-significant={result.significance.significant}>
            {result.significance.significant ? '达到显著性阈值' : '未达到显著性阈值'}
          </span>
        </p>
      )}
      <div className={styles.periodTables}>
        {tables.map(({ method, title, statistic }) => {
          const peaks = result.peaks[method] ?? []
          return (
            <div className={styles.peakTableWrap} key={method}>
              <table className={styles.peakTable}>
                <caption>{title}</caption>
                <thead>
                  <tr>
                    <th scope="col">周期（{unit}）</th><th scope="col">{statistic}</th><th scope="col">p 值（AR(1)）</th>
                  </tr>
                </thead>
                <tbody>
                  {peaks.map((peak) => (
                    <tr key={peak.period}>
                      <th scope="row">{formatNumberValue(peak.period, 6)}</th>
                      <td>{formatNumberValue(peak.statistic, 6)}</td><td>{formatNumberValue(peak.p_value, 6)}</td>
                    </tr>
                  ))}
                  {!peaks.length && <tr><td colSpan={3}>目标范围内未识别到显著周期。</td></tr>}
                </tbody>
              </table>
            </div>
          )
        })}
      </div>
    </div>
  )
}
