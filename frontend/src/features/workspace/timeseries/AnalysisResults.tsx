import { useMemo, useState } from 'react'

import type { PeriodResponse, PowerSpectrumResponse, TimeSeriesAnalysisResponse, WaveletResponse } from '../../../api/types'
import { EChartBox } from '../../../components/charts/EChartBox'
import { EmptyState } from '../../../components/common/EmptyState'
import { chart as chartTokens } from '../../../theme/tokens'
import { formatNumberValue } from '../chartOptions'
import { ResultHeader } from '../WorkspaceRequestFeedback'
import workspaceStyles from '../workspace.module.css'
import { buildGlobalWaveletOption, buildSpectrumOption, buildWaveletOption, timeUnit } from './analysisCharts'
import { spectrumAtPosition } from './spectrumData'
import styles from './timeseries.module.css'

function AnalysisResultHeader({ title, result }: { title: string; result: TimeSeriesAnalysisResponse }) {
  const interval = result.sampling_interval === null
    ? '不规则采样'
    : `采样间隔 ${formatNumberValue(result.sampling_interval)} ${timeUnit(result.time_unit)}`
  return <ResultHeader title={title} meta={`${result.variable} · ${result.sample_count} 个样本 · ${interval}`} />
}

export function PowerSpectrumResult({ result, periodRange }: { result: PowerSpectrumResponse; periodRange: [number, number] | null }) {
  const [positions, setPositions] = useState(() => new Map<string, number>())
  const [scale, setScale] = useState<'value' | 'log'>('value')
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
          <EChartBox option={option} height={370} ariaLabel="功率谱图" />
          <label className={styles.field}>
            <span>横坐标刻度</span>
            <select value={scale} onChange={event => setScale(event.target.value === 'log' ? 'log' : 'value')}>
              <option value="value">线性刻度</option>
              <option value="log">对数刻度</option>
            </select>
          </label>
          <div className={styles.peakTableWrap}>
            <table className={styles.peakTable}>
              <caption>显著性峰值</caption>
              <thead>
                <tr>
                  <th scope="col">编号</th><th scope="col">周期（{timeUnit(result.time_unit)}）</th>
                  <th scope="col">功率谱密度</th><th scope="col">最高显著性水平</th><th scope="col">对应阈值</th>
                </tr>
              </thead>
              <tbody>
                {data.peaks.map((peak, index) => (
                  <tr key={peak.period}>
                    <th scope="row">{index + 1}</th><td>{formatNumberValue(peak.period, 6)}</td>
                    <td>{formatNumberValue(peak.power, 6)}</td><td>{peak.level}%</td>
                    <td>{formatNumberValue(peak.threshold, 6)}</td>
                  </tr>
                ))}
                {!data.peaks.length && <tr><td colSpan={5}>所选周期范围内未检出达到 90% 阈值的局部峰。</td></tr>}
              </tbody>
            </table>
          </div>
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
