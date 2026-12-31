import { useMemo, useRef, useState } from 'react'

import type { SpatialAnalysisLayer, SpatialAnalysisResponse } from '../../../api/types'
import { DataExportButton } from '../../../components/charts/ChartExport'
import type { ChartData } from '../../../components/charts/chartData'
import { EChartBox } from '../../../components/charts/EChartBox'
import { EmptyState } from '../../../components/common/EmptyState'
import { buildLineOption, formatNumberValue } from '../chartOptions'
import { ContourMap } from '../map/ContourMap'
import type { ColorScale } from '../map/colorScale'
import { FieldAppearance, FieldColorbar } from '../map/FieldAppearance'
import { prepareField } from '../map/field'
import { fieldExport } from '../map/fieldExport'
import { ResultHeader } from '../WorkspaceRequestFeedback'
import styles from '../timeseries/timeseries.module.css'
import workspaceStyles from '../workspace.module.css'
import galleryStyles from './spatial.module.css'

const GALLERY_LABELS: Partial<Record<SpatialAnalysisResponse['method'], string>> = {
  eof: 'EOF 空间模态',
  'lag-correlation': '滞后相关图层',
}

function layerExport(result: SpatialAnalysisResponse, layer: SpatialAnalysisLayer): ChartData {
  const variable = layer.key === 'reference' ? result.reference_variable ?? result.variable : result.variable
  const attributes = {
    method: result.method, source_variable: variable,
    ...(result.reference_variable && { reference_variable: result.reference_variable }),
    ...(layer.explained_variance === null ? {} : { explained_variance: layer.explained_variance }),
    ...(layer.explained_variance_ratio === null ? {} : { explained_variance_ratio: layer.explained_variance_ratio }),
    ...(layer.significant && { significance_level: result.significance_level }),
  }
  const data = fieldExport({ ...result, values: layer.values, units: layer.units }, layer.key, `${variable}-${layer.label}`, attributes)
  const fields = [...data.fields]
  if (layer.key === 'change') {
    fields.push({ name: 'change_time', values: layer.values.map((row) => row.map((value) =>
      value === null ? null : result.time[value - 1] ?? null)) })
  }
  if (layer.significant) fields.push({ name: 'significant', values: layer.significant })
  return { ...data, fields }
}

function eofExport(result: SpatialAnalysisResponse): ChartData {
  return {
    filename: `${result.variable}-EOF-分解`,
    axes: [
      { name: 'mode', values: result.layers.map(({ key }) => Number(key.slice('eof-'.length))) },
      { name: 'lat', values: result.lat, units: 'degrees_north' },
      { name: 'lon', values: result.lon, units: 'degrees_east' },
      { name: 'time', values: result.time, units: typeof result.time[0] === 'number' ? result.time_unit : null },
    ],
    fields: [
      { name: 'EOF', values: result.layers.map(({ values }) => values), axes: [0, 1, 2], units: result.layers[0].units },
      { name: 'PC', values: result.layers.map(({ coefficients }) => coefficients ?? []), axes: [0, 3], units: result.coefficient_units },
      { name: 'explained_variance', values: result.layers.map(({ explained_variance }) => explained_variance), axes: [0] },
      { name: 'explained_variance_ratio', values: result.layers.map(({ explained_variance_ratio }) => explained_variance_ratio), axes: [0], units: '1' },
    ],
    attributes: { source_variable: result.variable, method: result.method },
  }
}

function SignificanceToggle({ level, checked, onChange }: {
  level: number
  checked: boolean
  onChange: (checked: boolean) => void
}) {
  return (
    <label className={styles.check}>
      <input type="checkbox" checked={checked} onChange={(event) => onChange(event.target.checked)} />
      显示显著格点（逐点 p ≤ {level}）
    </label>
  )
}

function SpatialLayerGallery({ result, label }: { result: SpatialAnalysisResponse; label: string }) {
  const [showSignificant, setShowSignificant] = useState(true)
  const sharedColorbar = useRef<HTMLDivElement>(null)
  const { panels, range } = useMemo(() => {
    const panels = result.layers.map((layer) => {
      const grid = prepareField({ lat: result.lat, lon: result.lon, values: layer.values })
      const line = layer.coefficients && buildLineOption({
        xValues: result.time, yValues: layer.coefficients, xName: '时间',
        seriesName: layer.label.replace('EOF', 'PC'), units: result.coefficient_units,
      })
      return { layer, grid, line }
    })
    let min = Infinity
    let max = -Infinity
    for (const { grid } of panels) {
      if (grid) {
        min = Math.min(min, grid.min)
        max = Math.max(max, grid.max)
      }
    }
    return { panels, range: min === Infinity ? null : { min, max } }
  }, [result])

  function renderGallery(scale: ColorScale | null) {
    return (
      <>
        {scale && <FieldColorbar scale={scale} ref={sharedColorbar} />}
        <section className={galleryStyles.gallery} aria-label={label}>
          {panels.map(({ layer, grid, line }) => (
            <article className={galleryStyles.panel} key={layer.key}>
              <h4>{layer.label}</h4>
              {layer.explained_variance_ratio !== null && (
                <p className={styles.hint}>
                  解释方差 {formatNumberValue(layer.explained_variance, 6)}
                  （{formatNumberValue(layer.explained_variance_ratio * 100, 2)}%）
                </p>
              )}
              {grid && scale ? (
                <ContourMap grid={grid} scale={scale} label={`${layer.label}等值图`} units={layer.units}
                  significant={showSignificant ? layer.significant ?? undefined : undefined} showColorbar={false}
                  exportData={layerExport(result, layer)} getSharedColorbar={() => sharedColorbar.current} />
              ) : <EmptyState compact title="此图层没有有效格点" />}
              {line && layer.coefficients && (
                <EChartBox option={line} height={240} ariaLabel={`${layer.label} 时间系数`} exportData={{
                  filename: `${result.variable}-${layer.label}-时间系数`, axes: [{ name: 'time', values: result.time }],
                  fields: [{ name: 'coefficient', values: layer.coefficients, units: result.coefficient_units }],
                }} />
              )}
            </article>
          ))}
        </section>
      </>
    )
  }

  return (
    <>
      {panels.some(({ grid, layer }) => grid && layer.significant) && (
        <SignificanceToggle level={result.significance_level} checked={showSignificant} onChange={setShowSignificant} />
      )}
      {range ? (
        <FieldAppearance range={range} settingsAbove>{renderGallery}</FieldAppearance>
      ) : renderGallery(null)}
    </>
  )
}

function PatternComparison({ result }: { result: SpatialAnalysisResponse }) {
  const panels = useMemo(() => result.layers.map((layer) => ({
    layer,
    grid: prepareField({ lat: result.lat, lon: result.lon, values: layer.values }),
  })), [result])

  return (
    <>
      <p>型态相关系数 {formatNumberValue(result.pattern_correlation, 6)} · {result.paired_cells} 个重合有效格点 · 非中心化</p>
      <section className={galleryStyles.gallery} aria-label="型态对比">
        {panels.map(({ layer, grid }) => (
          <article className={galleryStyles.panel} key={layer.key}>
            <h4>{layer.label}</h4>
            {layer.units && <p className={styles.hint}>单位 {layer.units}</p>}
            {grid ? (
              <FieldAppearance range={grid}>
                {(scale) => scale && (
                  <ContourMap grid={grid} scale={scale} label={`${layer.label}等值图`} units={layer.units}
                    exportData={layerExport(result, layer)} />
                )}
              </FieldAppearance>
            ) : <EmptyState compact title="此图层没有有效格点" />}
          </article>
        ))}
      </section>
    </>
  )
}

function SpatialLayerView({ result }: { result: SpatialAnalysisResponse }) {
  const [index, setIndex] = useState(0)
  const [showSignificant, setShowSignificant] = useState(true)
  const layer = result.layers[index]
  const grid = useMemo(() => prepareField({ lat: result.lat, lon: result.lon, values: layer.values }), [result, layer])
  const range = useMemo(() => grid && { min: grid.min, max: grid.max }, [grid])

  return (
    <>
      <div className={styles.controls}>
        {result.layers.length > 1 && (
          <label className={styles.field}>
            结果图层
            <select value={index} onChange={(event) => setIndex(Number(event.target.value))}>
              {result.layers.map(({ key, label }, i) => <option key={key} value={i}>{label}</option>)}
            </select>
          </label>
        )}
        {layer.significant && (
          <SignificanceToggle level={result.significance_level} checked={showSignificant} onChange={setShowSignificant} />
        )}
      </div>
      {grid ? (
        <FieldAppearance key={layer.key} range={range}>
          {(scale) => scale && (
            <ContourMap grid={grid} scale={scale} label={`${layer.label}等值图`} units={layer.units}
              significant={showSignificant ? layer.significant ?? undefined : undefined}
              exportData={layerExport(result, layer)}
              formatValue={layer.key === 'change' ? (value) => String(result.time[value - 1]) : undefined} />
          )}
        </FieldAppearance>
      ) : <EmptyState compact title={layer.key === 'change' ? '置信带内未检出候选突变时点' : '此图层没有有效格点'} />}
    </>
  )
}

export function SpatialAnalysisResult({ result }: { result: SpatialAnalysisResponse }) {
  const galleryLabel = GALLERY_LABELS[result.method]
  const isPattern = result.method === 'pattern-correlation'
  return (
    <div className={isPattern || galleryLabel
      ? `${workspaceStyles.chartPanel} ${galleryStyles.galleryContainer}` : workspaceStyles.chartPanel}>
      <ResultHeader title="分析结果" meta={[
        result.variable, result.reference_variable && `参考 ${result.reference_variable}`,
        result.time.length > 0 && `${result.time.length} 个时间步`,
      ].filter(Boolean).join(' · ')} />
      {result.method === 'eof' && result.layers.length > 0 && (
        <DataExportButton label="EOF 分解结果" data={eofExport(result)} />
      )}
      {isPattern ? <PatternComparison result={result} />
        : galleryLabel ? <SpatialLayerGallery result={result} label={galleryLabel} />
          : <SpatialLayerView result={result} />}
    </div>
  )
}
