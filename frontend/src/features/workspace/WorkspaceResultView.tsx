import { useMemo, type ReactNode } from 'react'

import { getClimatology, getRegionalMean, getVariableData } from '../../api/client'
import type { RoleKey, SelectionRequest, VariableDataResponse } from '../../api/types'
import { EChartBox } from '../../components/charts/EChartBox'
import { EmptyState } from '../../components/common/EmptyState'
import { buildLineOption, buildMatrixFieldOption, formatNumberValue } from './chartOptions'
import { useDatasetSession } from './DatasetSessionContext'
import { planVariableResult, type ResultView, type VariableResultPlan } from './dimensionMapping'
import type { ColorRange, ColorScale } from './map/colorScale'
import { ContourMap } from './map/ContourMap'
import { prepareField, type SpatialField } from './map/field'
import { DenseMatrixPlot } from './map/DenseMatrixPlot'
import { FieldAppearance, FieldColorbar } from './map/FieldAppearance'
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
import { useWorkspaceAnalysis } from './WorkspaceAnalysisContext'
import { RequestError, RequestLoading, ResultHeader } from './WorkspaceRequestFeedback'
import styles from './workspace.module.css'

type ResultRequest = {
  plan: Exclude<VariableResultPlan, { kind: 'unavailable' }>
  selection: SelectionRequest
}

const LOADING_LABEL = {
  climatology: '正在计算气候态空间场…',
  'regional-mean': '正在计算区域平均序列…',
  variable: '正在加载结果…',
}

async function loadResult(
  datasetId: string,
  { plan, selection }: ResultRequest,
  signal: AbortSignal,
) {
  switch (plan.kind) {
    case 'climatology':
      return { kind: plan.kind, data: await getClimatology(datasetId, selection, signal) }
    case 'regional-mean':
      return { kind: plan.kind, data: await getRegionalMean(datasetId, selection, signal) }
    case 'variable': {
      const { reduceDims, singletonDims } = plan
      const request = reduceDims.length ? { ...selection, reduce_dims: reduceDims } : selection
      const data = await getVariableData(datasetId, request, signal)
      return { kind: plan.kind, data: squeezeVariableData(data, singletonDims), reduceDims }
    }
  }
}

type LoadedResult = Awaited<ReturnType<typeof loadResult>>

interface SpatialPlot {
  range: ColorRange
  render: (scale: ColorScale) => ReactNode
}

function prepareMap(field: SpatialField, label: string): SpatialPlot | null {
  const grid = prepareField(field)
  if (!grid) return null
  return {
    range: { min: grid.min, max: grid.max },
    render: (scale) => <ContourMap grid={grid} scale={scale} label={label} units={field.units} />,
  }
}

function prepareSpatialPlot(
  result: LoadedResult,
  mapping: Record<RoleKey, string | null>,
): SpatialPlot | null {
  if (result.kind === 'climatology') {
    return prepareMap(result.data, '气候态空间场等值图')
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
    return prepareMap({ lat: latValues, lon: lonValues, values, units: data.units }, '二维空间场等值图')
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

  return {
    range,
    render: (scale) => dense ? (
      <DenseMatrixPlot
        x={{ name: xName, coordinates: xValues }}
        y={{ name: yName, coordinates: yValues }}
        values={values}
        units={units}
        scale={scale}
      />
    ) : (
      <div>
        <EChartBox
          option={buildMatrixFieldOption({ xValues, yValues, values, xName, yName, title, units, scale })}
          height={370}
          ariaLabel="二维空间场 ECharts 图"
        />
        <FieldColorbar scale={scale} />
      </div>
    ),
  }
}

function ResultPlot({
  result,
  variable,
  mapping,
  spatialPlot,
  plotLabel,
}: {
  result: LoadedResult
  variable: string
  mapping: Record<RoleKey, string | null>
  spatialPlot?: ReactNode
  plotLabel?: string
}) {
  const title = result.data.long_name || variable
  const unit = result.data.units ? ` · 单位 ${result.data.units}` : ''

  switch (result.kind) {
    case 'climatology':
      return (
        <>
          <ResultHeader title={title} meta={`气候态 · 时间步 ${result.data.time_count}${unit}`} />
          {spatialPlot}
        </>
      )
    case 'regional-mean': {
      const data = result.data
      const valueUnit = data.units ? ` ${data.units}` : ''
      return (
        <>
          <ResultHeader
            title={title}
            meta={`区域平均 · 整体均值 ${formatNumberValue(data.overall_mean)}${valueUnit} · ${data.time.length} 个时间步`}
          />
          <EChartBox
            option={buildLineOption({
              xValues: data.time,
              yValues: data.values,
              xName: 'time',
              seriesName: variable,
              units: data.units,
            })}
            height={380}
            ariaLabel="区域平均序列 ECharts 图"
          />
        </>
      )
    }
    case 'variable': {
      const { data, reduceDims } = result
      const shape = data.shape.join(' × ')
      const summary = reduceDims.length
        ? `对 ${reduceDims.join('、')} 求平均 · 形状 ${shape}`
        : `形状 ${shape}`
      return (
        <>
          <ResultHeader title={title} meta={[plotLabel, summary + unit].filter(Boolean).join(' · ')} />
          {spatialPlot ?? (
            <EChartBox
              option={buildLineOption({
                xValues: getVariableCoordinate(data, data.dims[0]),
                yValues: asNumericVector(data.values),
                xName: dimensionLabel(mapping, data.dims[0]),
                seriesName: data.variable,
                units: data.units,
              })}
              height={380}
              ariaLabel="变量序列 ECharts 图"
            />
          )}
        </>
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
  const spatial = useMemo(() => prepareSpatialPlot(result, mapping), [result, mapping])
  if (data.dims.length === 1) {
    return <ResultPlot result={result} mapping={mapping} variable={data.variable} plotLabel={plotLabel} />
  }
  if (!spatial) return <ResultPlot result={result} mapping={mapping} variable={data.variable}
    plotLabel={plotLabel} spatialPlot={<EmptyState title="没有可绘制的数值" />} />
  return (
    <FieldAppearance range={spatial.range}>
      {(scale) => <ResultPlot result={result} mapping={mapping} variable={data.variable} plotLabel={plotLabel}
        spatialPlot={scale && spatial.render(scale)} />}
    </FieldAppearance>
  )
}

export function WorkspaceResultView({ view }: { view: ResultView }) {
  const { dataset } = useDatasetSession()
  const { selectedVariable, roleMapping, mappingLoading, selectionResult } = useWorkspaceAnalysis()
  const { selection, errors } = selectionResult
  const plan = useMemo(
    () => selectedVariable && planVariableResult(view, selectedVariable, roleMapping),
    [view, selectedVariable, roleMapping],
  )
  const request = useMemo(
    () => selection && plan && plan.kind !== 'unavailable' ? { selection, plan } : null,
    [selection, plan],
  )
  const query = useAbortableQuery(dataset?.dataset_id, request, loadResult)
  const spatialPlot = useMemo(
    () => view === 'map' && query.data ? prepareSpatialPlot(query.data, roleMapping) : null,
    [view, query.data, roleMapping],
  )

  if (mappingLoading) return <RequestLoading label="正在读取维度映射…" />

  if (!dataset || !selectedVariable || !plan || plan.kind === 'unavailable') {
    const title = !dataset ? '请先选择数据集' : '请先选择数据变量'
    const empty = plan?.kind === 'unavailable' ? plan : { title }
    return <div className={styles.reservedView}><EmptyState {...empty} /></div>
  }
  const variable = selectedVariable.name
  const loadingLabel = LOADING_LABEL[plan.kind]

  function renderResult(scale?: ColorScale | null) {
    if (!selection) return <RequestError message={errors[0]} />
    if (query.loading) return <RequestLoading label={loadingLabel} />
    if (query.error) return <RequestError {...query.error} onRetry={query.reload} />
    if (!query.data) return null

    const plot = view === 'map'
      ? spatialPlot && scale ? spatialPlot.render(scale) : <EmptyState title="没有可绘制的数值" />
      : undefined
    return <ResultPlot result={query.data} variable={variable} mapping={roleMapping} spatialPlot={plot} />
  }

  return (
    <div className={styles.chartPanel}>
      {view === 'map' ? (
        <FieldAppearance key={JSON.stringify([dataset.dataset_id, variable])} range={spatialPlot?.range ?? null}>
          {renderResult}
        </FieldAppearance>
      ) : renderResult()}
    </div>
  )
}
