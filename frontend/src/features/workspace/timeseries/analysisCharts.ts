import type { CustomSeriesOption, EChartsOption, HeatmapSeriesOption, LineSeriesOption, XAxisComponentOption, YAXisComponentOption } from 'echarts'

import type { SummaryResponse, WaveletResponse } from '../../../api/types'
import { chart as chartTokens, colors } from '../../../theme/tokens'
import { buildLineOption, buildMatrixFieldOption, formatNumberValue } from '../chartOptions'
import { createColorScale } from '../map/colorScale'
import { matrixRange } from '../variableData'
import type { SpectrumData } from './spectrumData'

export const WAVELET_OUTLINE_COLOR = '#ff2525'
export type PeriodScale = 'value' | 'log'

export function timeUnit(unit: string) {
  const labels: Record<string, string> = { day: '天', month: '月', year: '年', coordinate: '坐标单位' }
  return Object.hasOwn(labels, unit) ? labels[unit] : unit
}

export function buildHistogramOption({ edges, counts }: SummaryResponse['histogram'], unit: string | null): EChartsOption {
  const labels = counts.map((_, i) => `[${edges[i]}, ${edges[i + 1]}${i === counts.length - 1 ? ']' : ')'}`)
  const axisLabel = { color: chartTokens.label, fontSize: 11, hideOverlap: true }
  return {
    animation: false,
    grid: { left: 14, right: 24, top: 34, bottom: 42, containLabel: true },
    xAxis: {
      type: 'category', data: labels, name: unit ? `数值（${unit}）` : '数值',
      nameLocation: 'middle', nameGap: 30, nameTextStyle: { color: chartTokens.label },
      axisLabel: { ...axisLabel, formatter: (_, index) => formatNumberValue(edges[index], 5) },
      axisLine: { lineStyle: { color: chartTokens.axis } },
      axisTick: { alignWithLabel: true },
    },
    yAxis: {
      type: 'value', minInterval: 1, name: '样本数', nameTextStyle: { color: chartTokens.label },
      axisLabel, splitLine: { lineStyle: { color: chartTokens.grid } },
    },
    tooltip: { trigger: 'axis', renderMode: 'richText', confine: true, axisPointer: { type: 'shadow' } },
    series: [{
      type: 'bar', name: '样本数', data: counts, barWidth: '96%',
      itemStyle: { color: colors.primary },
    }],
  }
}

export function buildVarianceContributionOption(
  components: { label: string; normalizedRatio: number | null }[],
): EChartsOption {
  const axisLabel = { color: chartTokens.label, fontSize: 11, hideOverlap: true }
  const percentage = (value: unknown) => typeof value === 'number' ? `${formatNumberValue(value, 2)}%` : '—'
  return {
    animation: false,
    grid: { left: 16, right: 20, top: 42, bottom: 20, containLabel: true },
    xAxis: {
      type: 'category', data: components.map(({ label }) => label), axisLabel,
      axisLine: { lineStyle: { color: chartTokens.axis } },
      axisTick: { alignWithLabel: true },
    },
    yAxis: {
      type: 'value', min: 0, name: '归一化方差占比（%）',
      nameTextStyle: { align: 'left', color: chartTokens.label },
      axisLabel, splitLine: { lineStyle: { color: chartTokens.grid } },
    },
    tooltip: {
      trigger: 'axis', renderMode: 'richText', confine: true,
      axisPointer: { type: 'shadow' }, valueFormatter: percentage,
    },
    series: [{
      type: 'bar', name: '归一化方差占比', barMaxWidth: 72,
      data: components.map(({ normalizedRatio }) => normalizedRatio === null ? null : normalizedRatio * 100),
      itemStyle: { color: colors.primary },
      label: { show: true, position: 'top', color: chartTokens.label, formatter: ({ value }) => percentage(value) },
      labelLayout: { hideOverlap: true },
    }],
  }
}

function thresholdLine(xValues: number[], threshold: (number | null)[], name: string, color: string): LineSeriesOption {
  return {
    type: 'line', name,
    data: xValues.map((value, index) => [value, threshold[index]]),
    showSymbol: xValues.length === 1,
    lineStyle: { type: 'dashed', width: 2, color },
    itemStyle: { color },
  }
}

export function buildSpectrumOption(
  data: SpectrumData, unit: string, scale: PeriodScale,
  seriesName = '功率谱密度', thresholdLabel = (level: string) => `${level}% 显著性阈值`,
): EChartsOption {
  const option = buildLineOption({
    xValues: data.periods, yValues: data.power, xName: `周期（${timeUnit(unit)}）`, seriesName,
  })
  const [powerLine] = option.series as LineSeriesOption[]
  const [min, max] = data.range
  const xAxis = option.xAxis as XAxisComponentOption
  return {
    ...option,
    xAxis: { ...xAxis, type: scale, ...(min < max && { min, max }),
      axisLabel: { ...xAxis.axisLabel, hideOverlap: true, formatter: (value: number) => formatNumberValue(value, 6) },
    } as XAxisComponentOption,
    series: [
      { ...powerLine, markPoint: {
        symbol: 'circle', symbolSize: 19,
        itemStyle: { color: colors.primaryHover, borderColor: colors.background, borderWidth: 1 },
        label: { show: true, position: 'inside', formatter: '{b}', color: colors.background, fontSize: 11 },
        data: data.peaks.map((peak, index) => ({ name: String(index + 1), coord: [peak.period, peak.power] })),
      } },
      ...data.thresholds.map(({ level, color, values }) => thresholdLine(data.periods, values, thresholdLabel(level), color)),
    ],
  }
}

function boundaryRuns(length: number, isBoundary: (index: number) => boolean): [number, number][] {
  const runs: [number, number][] = []
  let start = 0
  while (start < length) {
    if (!isBoundary(start)) {
      start++
      continue
    }
    let end = start + 1
    while (end < length && isBoundary(end)) end++
    runs.push([start, end])
    start = end
  }
  return runs
}

function waveletOutline(mask: boolean[][], columns: number): CustomSeriesOption | null {
  const rows = mask.length
  const segments: [number, number, number, number][] = []
  // 只保留显著色块的外缘，合并同一直线上的相邻边以减少绘制开销。
  for (let row = 0; row <= rows; row++) {
    const runs = boundaryRuns(columns, (column) => Boolean(mask[row - 1]?.[column]) !== Boolean(mask[row]?.[column]))
    for (const [start, end] of runs) segments.push([start, row, end, row])
  }
  for (let column = 0; column <= columns; column++) {
    const runs = boundaryRuns(rows, (row) => Boolean(mask[row][column - 1]) !== Boolean(mask[row][column]))
    for (const [start, end] of runs) segments.push([column, start, column, end])
  }
  if (!segments.length) return null

  return {
    type: 'custom', coordinateSystem: 'cartesian2d', data: [[0, 0]], silent: true, clip: true, z: 6,
    renderItem: ({ coordSys }) => {
      const { x, y, width, height } = coordSys as { type: 'cartesian2d'; x: number; y: number; width: number; height: number }
      const point = (column: number, row: number) => `${x + column * width / columns} ${y + height - row * height / rows}`
      return {
        type: 'path',
        shape: { pathData: segments.map(([x1, y1, x2, y2]) => `M${point(x1, y1)}L${point(x2, y2)}`).join('') },
        style: { fill: 'none', stroke: WAVELET_OUTLINE_COLOR, lineWidth: 2, lineCap: 'square' },
      }
    },
  }
}

function insideCone(result: WaveletResponse, column: number, row: number) {
  return result.period[row] <= result.coi[column]
}

export function waveletPlotData(result: WaveletResponse, significantOnly: boolean) {
  const mask = result.significance.map((row, y) => row.map((ratio, x) => ratio > 1 && (!significantOnly || insideCone(result, x, y))))
  const values = significantOnly
    ? result.power.map((row, y) => row.map((power, x) => mask[y][x] ? power : null))
    : result.power
  return { mask, values }
}

export function buildWaveletOption(
  result: WaveletResponse, significantOnly: boolean, { mask, values } = waveletPlotData(result, significantOnly),
): EChartsOption | null {
  const range = matrixRange(result.power)
  const { period, time, coi, significance } = result
  if (!range || !period.length || !time.length) return null
  if (significantOnly && !values.some((row) => row.some((value) => value !== null))) return null
  const outline = waveletOutline(mask, time.length)
  const scale = createColorScale(range, 'Viridis', 16)
  const periodName = `周期（${timeUnit(result.time_unit)}）`
  const base = buildMatrixFieldOption({
    // 保留 CF 日历标签，不用浏览器公历解析。
    xValues: time.map((value) => typeof value === 'string' ? value.replace(/T00:00:00(?:\.0+)?$/, '') : value),
    yValues: period.map((value) => formatNumberValue(value, 4)),
    values, xName: '时间', yName: periodName, title: '小波功率', scale,
  })
  const [heatmap] = base.series as HeatmapSeriesOption[]
  // 小波尺度按几何级数排列。半个色块的边距对齐对数轴和热图的周期中心。
  const halfStep = period.length > 1 ? Math.sqrt(period[1] / period[0]) : Math.sqrt(2)
  const minPeriod = period[0] / halfStep
  const maxPeriod = period[period.length - 1] * halfStep
  const conePoints = coi.map((value, index) => [index, Math.max(minPeriod, Math.min(maxPeriod, value))])
  return {
    ...base,
    grid: { left: 18, right: 95, top: 34, bottom: 62, containLabel: true },
    yAxis: [
      base.yAxis as YAXisComponentOption,
      { type: 'log', show: false, min: minPeriod, max: maxPeriod },
    ],
    tooltip: {
      trigger: 'item', renderMode: 'richText', confine: true,
      formatter: (params: unknown) => {
        if (typeof params !== 'object' || params === null || !('value' in params) || !Array.isArray(params.value)) return ''
        const [x, y, power] = params.value as [number, number, number]
        const timeLabel = time[x] ?? '—'
        if ('seriesIndex' in params && params.seriesIndex === 1) {
          return [`时间 ${timeLabel}`, `影响锥 ${formatNumberValue(coi[x])} ${timeUnit(result.time_unit)}`].join('\n')
        }
        return [
          `时间 ${timeLabel}`, `${periodName} ${formatNumberValue(period[y])}`,
          `小波功率 ${formatNumberValue(power)}`,
          `显著性比值 ${formatNumberValue(significance[y]?.[x])}`,
          insideCone(result, x, y) ? '影响锥内' : '影响锥外',
        ].join('\n')
      },
    },
    visualMap: {
      type: 'continuous', seriesIndex: 0, dimension: 2, min: range.min, max: range.max,
      inRange: { color: scale.colors }, calculable: false,
      right: 8, top: 'middle', itemWidth: 12, itemHeight: 125,
      text: [formatNumberValue(range.max), formatNumberValue(range.min)],
      textStyle: { color: chartTokens.label, fontSize: 11 },
    },
    series: [
      { ...heatmap, progressive: 4000, itemStyle: { borderWidth: 0 }, z: 2 },
      {
        type: 'line', name: '影响锥（COI）', yAxisIndex: 1, showSymbol: false, z: 4,
        data: conePoints, lineStyle: { color: colors.textPrimary, width: 3 },
      },
      {
        type: 'line', yAxisIndex: 1, showSymbol: false, silent: true, z: 5,
        data: conePoints, lineStyle: { color: colors.background, type: 'dashed', width: 1.5 },
      },
      ...(outline ? [outline] : []),
    ],
  }
}
