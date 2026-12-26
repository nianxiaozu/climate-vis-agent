import type { EChartsOption, HeatmapSeriesOption, LineSeriesOption, XAxisComponentOption, YAXisComponentOption } from 'echarts'

import type { WaveletResponse } from '../../../api/types'
import { chart as chartTokens, colors } from '../../../theme/tokens'
import { buildLineOption, buildMatrixFieldOption, formatNumberValue } from '../chartOptions'
import { createColorScale } from '../map/colorScale'
import { matrixRange } from '../variableData'
import type { SpectrumData } from './spectrumData'

export function timeUnit(unit: string) {
  const labels: Record<string, string> = { day: '天', month: '月', year: '年', coordinate: '坐标单位' }
  return Object.hasOwn(labels, unit) ? labels[unit] : unit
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

export function buildSpectrumOption(data: SpectrumData, unit: string, scale: 'value' | 'log'): EChartsOption {
  const option = buildLineOption({
    xValues: data.periods, yValues: data.power, xName: `周期（${timeUnit(unit)}）`, seriesName: '功率谱密度',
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
      ...data.thresholds.map(({ level, color, values }) => thresholdLine(data.periods, values, `${level}% 显著性阈值`, color)),
    ],
  }
}

export function buildGlobalWaveletOption(result: WaveletResponse) {
  const { period, power, global_ws, global_signif } = result
  // 全局谱是每个周期的功率在整个时间轴上的均值。旧版响应只含功率矩阵。
  const globalPower = global_ws?.length === period.length ? global_ws : period.map((_, index) => {
    const row = power[index]
    return row?.length ? row.reduce((sum, point) => sum + point, 0) / row.length : null
  })
  if (!globalPower.some((value) => value !== null)) return null
  const option = buildLineOption({
    xValues: period, yValues: globalPower, xName: `周期（${timeUnit(result.time_unit)}）`, seriesName: '全局小波功率',
  })
  const threshold = global_signif?.length === period.length ? global_signif : undefined
  return {
    option: threshold ? { ...option, series: [...option.series as LineSeriesOption[], thresholdLine(period, threshold, '全局显著性阈值', chartTokens.palette[1])] } : option,
    hasThreshold: !!threshold,
  }
}

function insideCone(result: WaveletResponse, column: number, row: number) {
  return result.period[row] <= result.coi[column]
}

export function buildWaveletOption(result: WaveletResponse, significantOnly: boolean): EChartsOption | null {
  const range = matrixRange(result.power)
  if (!range || !result.period.length || !result.time.length) return null
  const { period, time, significance, coi } = result
  const values = significantOnly
    ? result.power.map((row, y) => row.map((power, x) => significance[y][x] > 1 && insideCone(result, x, y) ? power : null))
    : result.power
  if (significantOnly && !values.some((row) => row.some((value) => value !== null))) return null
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
    ],
  }
}
