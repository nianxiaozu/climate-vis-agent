import { useMemo, useState } from 'react'

import type { SpatialAnalysisResponse } from '../../../api/types'
import { EChartBox } from '../../../components/charts/EChartBox'
import { EmptyState } from '../../../components/common/EmptyState'
import { buildLineOption, formatNumberValue } from '../chartOptions'
import { ContourMap } from '../map/ContourMap'
import { FieldAppearance } from '../map/FieldAppearance'
import { prepareField } from '../map/field'
import { ResultHeader } from '../WorkspaceRequestFeedback'
import styles from '../timeseries/timeseries.module.css'
import workspaceStyles from '../workspace.module.css'

export function SpatialAnalysisResult({ result }: { result: SpatialAnalysisResponse }) {
  const [index, setIndex] = useState(0)
  const [showSignificant, setShowSignificant] = useState(true)
  const layer = result.layers[index]
  const grid = useMemo(() => prepareField({ lat: result.lat, lon: result.lon, values: layer.values }), [result, layer])
  const line = useMemo(() => layer.coefficients && buildLineOption({
    xValues: result.time, yValues: layer.coefficients, xName: '时间',
    seriesName: layer.label.replace('EOF', 'PC'), units: result.coefficient_units,
  }), [result, layer])
  const range = useMemo(() => grid && { min: grid.min, max: grid.max }, [grid])
  const percent = layer.explained_variance_ratio == null
    ? null : formatNumberValue(layer.explained_variance_ratio * 100, 2)

  return (
    <div className={workspaceStyles.chartPanel}>
      <ResultHeader title="分析结果" meta={[
        result.variable, result.reference_variable && `参考 ${result.reference_variable}`,
        result.time.length > 0 && `${result.time.length} 个时间步`,
      ].filter(Boolean).join(' · ')} />
      {result.method === 'pattern-correlation' && (
        <p>型态相关系数 {formatNumberValue(result.pattern_correlation, 6)} · {result.paired_cells} 个重合有效格点 · 非中心化</p>
      )}
      <div className={styles.controls}>
        {result.layers.length > 1 && (
          <label className={styles.field}>
            {result.method === 'eof' ? '空间模态' : '结果图层'}
            <select value={index} onChange={(event) => setIndex(Number(event.target.value))}>
              {result.layers.map(({ key, label }, i) => <option key={key} value={i}>{label}</option>)}
            </select>
          </label>
        )}
        {percent !== null && <span>解释方差 {formatNumberValue(layer.explained_variance, 6)}（{percent}%）</span>}
        {layer.significant && (
          <label className={styles.check}>
            <input type="checkbox" checked={showSignificant} onChange={(event) => setShowSignificant(event.target.checked)} />
            显示显著格点（逐点 p ≤ {result.significance_level}）
          </label>
        )}
      </div>
      {grid ? (
        <FieldAppearance key={layer.key} range={range}>
          {(scale) => scale && (
            <ContourMap grid={grid} scale={scale} label={`${layer.label}等值图`} units={layer.units}
              significant={showSignificant ? layer.significant ?? undefined : undefined}
              formatValue={layer.key === 'change' ? (value) => String(result.time[value - 1]) : undefined} />
          )}
        </FieldAppearance>
      ) : <EmptyState compact title={layer.key === 'change' ? '置信带内未检出候选突变时点' : '此图层没有有效格点'} />}
      {line && <EChartBox option={line} height={320} ariaLabel={`${layer.label} 时间系数`} />}
    </div>
  )
}
