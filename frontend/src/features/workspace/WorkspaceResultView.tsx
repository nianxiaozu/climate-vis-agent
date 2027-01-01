import { useMemo, useState, type ReactNode } from 'react'

import { getRegionalMean, getSpatialField, getVariableData } from '../../api/client'
import type {
  RangeBound, RoleKey, SelectionRequest, SpatialFieldMethod, SpatialFieldRequest, VariableDataRequest, VariableDataResponse,
} from '../../api/types'
import { EChartBox } from '../../components/charts/EChartBox'
import type { ChartData } from '../../components/charts/chartData'
import { EmptyState } from '../../components/common/EmptyState'
import { buildLineOption, buildMatrixFieldOption, formatNumberValue } from './chartOptions'
import { useDatasetSession } from './DatasetSessionContext'
import { planVariableResult, type ResultView } from './dimensionMapping'
import type { ColorRange, ColorScale } from './map/colorScale'
import { ContourMap } from './map/ContourMap'
import { prepareField, type SpatialField } from './map/field'
import { fieldExport } from './map/fieldExport'
import { DenseMatrixPlot } from './map/DenseMatrixPlot'
import { FieldAppearance, FieldColorbar } from './map/FieldAppearance'
import { FIELD_LABELS, SpatialFieldControls } from './map/SpatialFieldControls'
import { useAbortableQuery } from './useAbortableQuery'
import {
  asNumericMatrix,
  asNumericVector,
  dimensionLabel,
  getVariableCoordinate,
  matrixRange,
  squeezeVariableData,
  transposeMatrix,
} from './variableData'
import { useWorkspaceAnalysis, type DatasetAnalysisValue } from './WorkspaceAnalysisContext'
import { RequestError, RequestLoading, ResultHeader } from './WorkspaceRequestFeedback'
import styles from './workspace.module.css'

type ResultRequest =
  | { kind: 'spatial-field'; body: SpatialFieldRequest }
  | { kind: 'regional-mean'; body: SelectionRequest }
  | { kind: 'variable'; body: VariableDataRequest; reduceDims: string[]; singletonDims: string[] }

async function loadResult(
  datasetId: string,
  request: ResultRequest,
  signal: AbortSignal,
) {
  const { kind, body } = request
  switch (kind) {
    case 'spatial-field':
      return { kind, method: body.method, data: await getSpatialField(datasetId, body, signal) }
    case 'regional-mean':
      return { kind, data: await getRegionalMean(datasetId, body, signal) }
    case 'variable': {
      const { reduceDims, singletonDims } = request
      const data = await getVariableData(datasetId, body, signal)
      return { kind, data: squeezeVariableData(data, singletonDims), reduceDims }
    }
  }
}

type LoadedResult = Awaited<ReturnType<typeof loadResult>>

interface SpatialPlot {
  range: ColorRange
  render: (scale: ColorScale, heading: ReactNode) => ReactNode
}

function emptySpatialPlot(heading: ReactNode) {
  return <>{heading}<EmptyState title="没有可绘制的数值" /></>
}

function prepareMap(field: SpatialField, label: string, exportData: ChartData): SpatialPlot | null {
  const grid = prepareField(field)
  if (!grid) return null
  return {
    range: { min: grid.min, max: grid.max },
    render: (scale, heading) => <ContourMap grid={grid} scale={scale} label={label} units={field.units}
      exportData={exportData} heading={heading} />,
  }
}

function prepareSpatialPlot(
  result: LoadedResult,
  mapping: Record<RoleKey, string | null>,
  variable: string,
): SpatialPlot | null {
  if (result.kind === 'spatial-field') {
    const label = result.method === 'climatology' ? '气候态空间场' : FIELD_LABELS[result.method]
    const { baseline_time_range: baseline } = result.data
    return prepareMap(result.data, `${label}等值图`, fieldExport(result.data, variable, `${variable}-${label}`, {
      method: result.method, time_count: result.data.time_count,
      ...(baseline && { baseline_start: baseline[0], baseline_end: baseline[1] }),
    }))
  }
  if (result.kind !== 'variable') return null

  const { data } = result
  const [first, second] = data.dims
  if (!second) return null
  const matrix = asNumericMatrix(data.values)
  const { lat, lon } = mapping
  if (lat && lon && data.dims.includes(lat) && data.dims.includes(lon)) {
    const latValues = getVariableCoordinate(data, lat)
    const lonValues = getVariableCoordinate(data, lon)
    const values = first === lat ? matrix : transposeMatrix(matrix, latValues.length, lonValues.length)
    const field = { lat: latValues, lon: lonValues, values, units: data.units }
    return prepareMap(field, '二维空间场等值图', fieldExport(field, data.variable, `${data.variable}-空间场`))
  }

  const range = matrixRange(matrix)
  if (!range) return null

  const [xName, yName] = first === mapping.time ? [first, second] : [second, first]
  const xValues = getVariableCoordinate(data, xName)
  const yValues = getVariableCoordinate(data, yName)
  const values = first === yName
    ? matrix
    : transposeMatrix(matrix, yValues.length, xValues.length)
  const dense = Math.max(xValues.length, yValues.length) > 512 || xValues.length * yValues.length > 65_536
  const { units } = data
  const title = data.long_name || data.variable
  const exportData: ChartData = {
    filename: `${data.variable}-二维场`,
    axes: [{ name: yName, values: yValues }, { name: xName, values: xValues }],
    fields: [{ name: data.variable, values, units }],
  }

  return {
    range,
    render: (scale, heading) => dense ? (
      <DenseMatrixPlot
        x={{ name: xName, coordinates: xValues }}
        y={{ name: yName, coordinates: yValues }}
        values={values}
        units={units}
        scale={scale}
        exportData={exportData}
        heading={heading}
      />
    ) : (
      <EChartBox
        option={buildMatrixFieldOption({ xValues, yValues, values, xName, yName, title, units, scale })}
        height={370}
        ariaLabel="二维空间场 ECharts 图"
        exportData={exportData}
        heading={heading}
        footer={<FieldColorbar scale={scale} />}
      />
    ),
  }
}

function ResultPlot({
  result,
  variable,
  mapping,
  renderSpatialPlot,
  plotLabel,
}: {
  result: LoadedResult
  variable: string
  mapping: Record<RoleKey, string | null>
  renderSpatialPlot?: (heading: ReactNode) => ReactNode
  plotLabel?: string
}) {
  const title = result.data.long_name || variable
  const unit = result.data.units ? ` · 单位 ${result.data.units}` : ''

  switch (result.kind) {
    case 'spatial-field': {
      const baseline = result.data.baseline_time_range
      const heading = <ResultHeader title={title} meta={[
        FIELD_LABELS[result.method],
        `时间步 ${result.data.time_count}`,
        baseline && `当前时段均值减去基准时段均值（${baseline.join(' – ')}）`,
      ].filter(Boolean).join(' · ') + unit} />
      return renderSpatialPlot ? renderSpatialPlot(heading) : heading
    }
    case 'regional-mean': {
      const data = result.data
      const valueUnit = data.units ? ` ${data.units}` : ''
      return (
        <EChartBox
          heading={<ResultHeader title={title}
            meta={`区域平均 · 整体均值 ${formatNumberValue(data.overall_mean)}${valueUnit} · ${data.time.length} 个时间步`} />}
          option={buildLineOption({
            xValues: data.time,
            yValues: data.values,
            xName: 'time',
            seriesName: variable,
            units: data.units,
          })}
          height={380}
          ariaLabel="区域平均序列 ECharts 图"
          exportData={{ filename: `${variable}-区域平均`, axes: [{ name: 'time', values: data.time }],
            fields: [{ name: variable, values: data.values, units: data.units }] }}
        />
      )
    }
    case 'variable': {
      const { data, reduceDims } = result
      const shape = data.shape.join(' × ')
      const summary = reduceDims.length
        ? `对 ${reduceDims.join('、')} 求平均 · 形状 ${shape}`
        : `形状 ${shape}`
      const heading = <ResultHeader title={title} meta={[plotLabel, summary + unit].filter(Boolean).join(' · ')} />
      if (renderSpatialPlot) return renderSpatialPlot(heading)
      const xValues = getVariableCoordinate(data, data.dims[0])
      const yValues = asNumericVector(data.values)
      return (
        <EChartBox
          heading={heading}
          option={buildLineOption({
            xValues,
            yValues,
            xName: dimensionLabel(mapping, data.dims[0]),
            seriesName: data.variable,
            units: data.units,
          })}
          height={380}
          ariaLabel="变量序列 ECharts 图"
          exportData={{ filename: `${variable}-序列`, axes: [{ name: data.dims[0], values: xValues }],
            fields: [{ name: data.variable, values: yValues, units: data.units }] }}
        />
      )
    }
  }
}

/** 渲染已经计算好的变量切片，无需再向数据接口发起请求。 */
export function VariablePreviewPlot({ data, mapping, reduceDims, plotLabel }: {
  data: VariableDataResponse
  mapping: Record<RoleKey, string | null>
  reduceDims?: string[] | null
  plotLabel?: string
}) {
  const result = useMemo(
    () => ({ kind: 'variable' as const, data, reduceDims: reduceDims ?? [] }),
    [data, reduceDims],
  )
  const spatial = useMemo(() => prepareSpatialPlot(result, mapping, data.variable), [result, mapping, data.variable])
  if (data.dims.length === 1) {
    return <ResultPlot result={result} mapping={mapping} variable={data.variable} plotLabel={plotLabel} />
  }
  if (!spatial) return <ResultPlot result={result} mapping={mapping} variable={data.variable}
    plotLabel={plotLabel} renderSpatialPlot={emptySpatialPlot} />
  return (
    <FieldAppearance range={spatial.range}>
      {(scale) => <ResultPlot result={result} mapping={mapping} variable={data.variable} plotLabel={plotLabel}
        renderSpatialPlot={scale ? (heading) => spatial.render(scale, heading) : emptySpatialPlot} />}
    </FieldAppearance>
  )
}

export function WorkspaceResultView({ view }: { view: ResultView }) {
  const { dataset } = useDatasetSession()
  const analysis = useWorkspaceAnalysis()
  const datasetId = dataset?.dataset_id
  const key = JSON.stringify([view, datasetId, analysis.selectedVariable?.name, analysis.roleMapping.time])
  return <WorkspaceVariableResult key={key} view={view} datasetId={datasetId} analysis={analysis} />
}

function WorkspaceVariableResult({ view, datasetId, analysis }: {
  view: ResultView; datasetId: string | undefined; analysis: DatasetAnalysisValue
}) {
  const { selectedVariable, roleMapping, mappingLoading, selectionResult } = analysis
  const { selection, errors } = selectionResult
  const [method, setMethod] = useState<SpatialFieldMethod>('climatology')
  const [baseline, setBaseline] = useState<[RangeBound, RangeBound] | null>(null)
  const plan = useMemo(
    () => selectedVariable && planVariableResult(view, selectedVariable, roleMapping),
    [view, selectedVariable, roleMapping],
  )
  const request = useMemo<ResultRequest | null>(() => {
    if (!selection || !plan || plan.kind === 'unavailable') return null
    if (plan.kind === 'regional-mean') return { kind: plan.kind, body: selection }
    const body = plan.reduceDims.length ? { ...selection, reduce_dims: plan.reduceDims } : selection
    if (plan.kind === 'variable') return { ...plan, body }
    if (method === 'difference') {
      return baseline && { kind: plan.kind, body: { ...body, method, baseline_time_range: baseline } }
    }
    return { kind: plan.kind, body: { ...body, method } }
  }, [selection, plan, method, baseline])
  const query = useAbortableQuery(datasetId, request, loadResult)
  const spatialPlot = useMemo(
    () => view === 'map' && query.data && selectedVariable ? prepareSpatialPlot(query.data, roleMapping, selectedVariable.name) : null,
    [view, query.data, roleMapping, selectedVariable],
  )

  if (mappingLoading) return <RequestLoading label="正在读取维度映射…" />

  if (!datasetId || !selectedVariable || !plan || plan.kind === 'unavailable') {
    const title = !datasetId ? '请先选择数据集' : '请先选择数据变量'
    const empty = plan?.kind === 'unavailable' ? plan : { title }
    return <div className={styles.reservedView}><EmptyState {...empty} /></div>
  }
  const variable = selectedVariable.name
  const loadingLabel = plan.kind === 'spatial-field'
    ? `正在计算${method === 'climatology' ? '气候态空间场' : FIELD_LABELS[method]}…`
    : plan.kind === 'regional-mean' ? '正在计算区域平均序列…' : '正在加载结果…'

  function renderResult(scale?: ColorScale | null) {
    if (!selection) return <RequestError message={errors[0]} />
    if (query.loading) return <RequestLoading label={loadingLabel} />
    if (query.error) return <RequestError {...query.error} onRetry={query.reload} />
    if (!query.data) return null

    const renderSpatialPlot = view === 'map' ? (heading: ReactNode) => (
      spatialPlot && scale ? spatialPlot.render(scale, heading) : emptySpatialPlot(heading)
    ) : undefined
    return <ResultPlot result={query.data} variable={variable} mapping={roleMapping} renderSpatialPlot={renderSpatialPlot} />
  }

  return (
    <div className={styles.chartPanel}>
      {view === 'map' && plan.kind === 'spatial-field' && (
        <SpatialFieldControls method={method} onMethod={setMethod} onBaseline={setBaseline} />
      )}
      {view === 'map' ? (
        <FieldAppearance range={spatialPlot?.range ?? null}>{renderResult}</FieldAppearance>
      ) : renderResult()}
    </div>
  )
}
