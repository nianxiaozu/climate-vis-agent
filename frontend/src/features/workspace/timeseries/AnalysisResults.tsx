import { useMemo, useState } from 'react'

import type { PeriodResponse, PowerSpectrumResponse, TimeSeriesAnalysisResponse, WaveletResponse } from '../../../api/types'
import { EChartBox } from '../../../components/charts/EChartBox'
import { EmptyState } from '../../../components/common/EmptyState'
import { chart as chartTokens } from '../../../theme/tokens'
import { formatNumberValue } from '../chartOptions'
import { asNumericVector } from '../variableData'
import { ResultHeader } from '../WorkspaceRequestFeedback'
import workspaceStyles from '../workspace.module.css'
import { buildGlobalWaveletOption, buildSpectrumOption, buildWaveletOption, timeUnit } from './analysisCharts'
import styles from './timeseries.module.css'

function AnalysisResultHeader({ title, result }: { title: string; result: TimeSeriesAnalysisResponse }) {
  const interval = result.sampling_interval === null
    ? '不规则采样'
    : `采样间隔 ${formatNumberValue(result.sampling_interval)} ${timeUnit(result.time_unit)}`
  return <ResultHeader title={title} meta={`${result.variable} · ${result.sample_count} 个样本 · ${interval}`} />
}

export function PowerSpectrumResult({ result }: { result: PowerSpectrumResponse }) {
  const [positions, setPositions] = useState(() => new Map<string, number>())
  const dimensions = result.dims.slice(0, -1)
  const spectrum = dimensions.reduce((values, dim) =>
    Array.isArray(values) ? values[positions.get(dim) ?? 0] ?? [] : [], result.power)
  const power = asNumericVector(spectrum)
  const option = power.some((value) => value !== null) ? buildSpectrumOption(result, power) : null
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
      {option ? (
        <>
          {result.significance_level !== null && (
            <p className={styles.legend}>
              <span className={styles.legendLine} style={{ color: chartTokens.palette[1] }} aria-hidden="true" />
              红噪声显著性阈值（{result.significance_level * 100}%）
            </p>
          )}
          <EChartBox option={option} height={370} ariaLabel="功率谱图" />
        </>
      ) : <EmptyState compact title="该位置没有可绘制的功率" />}
    </div>
  )
}

export function WaveletResult({ result }: { result: WaveletResponse }) {
  const [significantOnly, setSignificantOnly] = useState(false)
  const option = useMemo(() => buildWaveletOption(result, significantOnly), [result, significantOnly])
  const globalSpectrum = useMemo(() => buildGlobalWaveletOption(result), [result])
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
          <span className={styles.legend}>
            <span className={styles.legendLine} aria-hidden="true" />影响锥（COI）
          </span>
        )}
      </div>
      {option ? <EChartBox option={option} height={420} ariaLabel="小波功率热力图与影响锥" /> : (
        <EmptyState compact title={significantOnly ? '影响锥内没有达到阈值的功率' : '没有可绘制的小波功率'} />
      )}
      {globalSpectrum && (
        <section className={styles.globalSpectrum} aria-label="全局小波谱">
          <div className={styles.controls}>
            <h3>全局小波谱</h3>
            {globalSpectrum.hasThreshold ? (
              <span className={styles.legend}>
                <span className={styles.legendLine} style={{ color: chartTokens.palette[1] }} aria-hidden="true" />
                全局显著性阈值（{result.significance_level * 100}%）
              </span>
            ) : <span className={styles.hint}>当前响应未提供全局显著性阈值。</span>}
          </div>
          <EChartBox option={globalSpectrum.option} height={280} ariaLabel="全局小波谱图" />
        </section>
      )}
    </div>
  )
}

export function PeriodResult({ result }: { result: PeriodResponse }) {
  const title = result.method === 'spectral_peak' ? '谱峰识别结果' : '自相关峰识别结果'
  const significance = result.significance
  return (
    <div className={workspaceStyles.chartPanel}>
      <AnalysisResultHeader title={title} result={result} />
      {result.period === null ? <EmptyState compact title="未识别到候选周期" /> : (
        <dl className={styles.metrics}>
          <div><dt>候选周期</dt><dd>{formatNumberValue(result.period)} {timeUnit(result.time_unit)}</dd></div>
          {significance && (
            <>
              <div><dt>p 值</dt><dd>{formatNumberValue(significance.p_value, 6)}</dd></div>
              <div><dt>置信水平</dt><dd>{significance.level * 100}%</dd></div>
              <div>
                <dt>AR(1) 检验</dt>
                <dd className={significance.significant ? styles.significant : undefined}>
                  {significance.significant ? '显著' : '未达阈值'}
                </dd>
              </div>
            </>
          )}
        </dl>
      )}
    </div>
  )
}
