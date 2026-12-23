import type { EChartsOption, LineSeriesOption } from 'echarts'

import type { CoordinateValue } from '../../api/types'
import { chart as chartTokens, colors } from '../../theme/tokens'

const AXIS_LABEL = { color: chartTokens.label, fontSize: 11 }
const AXIS_LINE = { lineStyle: { color: chartTokens.axis } }
const SPLIT_LINE = { lineStyle: { color: chartTokens.grid } }
const TITLE_STYLE = {
  color: colors.textPrimary,
  fontSize: 14,
  fontWeight: 600 as const,
}
const SUBTITLE_STYLE = { color: colors.textSecondary, fontSize: 11 }
const VISUAL_MAP_COLORS = [
  colors.backgroundHover,
  '#D4D2F4',
  chartTokens.palette[0],
  '#3D399B',
]

export function formatNumberValue(value: unknown, digits = 4): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) {
    return '—'
  }
  return Number.isInteger(value) ? String(value) : value.toFixed(digits)
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function isFiniteNumber(value: unknown): value is number {
  return typeof value === 'number' && Number.isFinite(value)
}

/** 仅把公历可解析的 ISO 字符串视为 time 轴；非标准古气候日历回退为 category。 */
export function isGregorianIsoDate(value: string): boolean {
  const match =
    /^(\d{4})-(\d{2})-(\d{2})(?:[T ](\d{2}):(\d{2})(?::(\d{2})(?:\.\d+)?)?)?$/.exec(
      value.trim(),
    )
  if (!match) {
    return false
  }
  const year = Number(match[1])
  const month = Number(match[2])
  const day = Number(match[3])
  const hour = Number(match[4] ?? 0)
  const minute = Number(match[5] ?? 0)
  const second = Number(match[6] ?? 0)
  if (
    month < 1 ||
    month > 12 ||
    day < 1 ||
    day > 31 ||
    hour > 23 ||
    minute > 59 ||
    second > 59
  ) {
    return false
  }
  const date = new Date(Date.UTC(2000, month - 1, day, hour, minute, second))
  date.setUTCFullYear(year)
  return (
    date.getUTCFullYear() === year &&
    date.getUTCMonth() === month - 1 &&
    date.getUTCDate() === day &&
    date.getUTCHours() === hour &&
    date.getUTCMinutes() === minute &&
    date.getUTCSeconds() === second
  )
}

function axisBase(name: string) {
  return {
    name,
    nameTextStyle: { color: chartTokens.label, fontSize: 11 },
    axisLabel: AXIS_LABEL,
    axisLine: AXIS_LINE,
    axisTick: { show: false },
  }
}

export interface LineOptionInput {
  xValues: CoordinateValue[]
  yValues: (number | null)[]
  xName: string
  seriesName: string
  title: string
  subtitle?: string
  units?: string | null
}

export function buildLineOption({
  xValues,
  yValues,
  xName,
  seriesName,
  title,
  subtitle,
  units,
}: LineOptionInput): EChartsOption {
  const numericX =
    xValues.length > 0 && xValues.every((value) => typeof value === 'number')
  const timeX =
    !numericX &&
    xValues.length > 0 &&
    xValues.every(
      (value) => typeof value === 'string' && isGregorianIsoDate(value),
    )
  const labels = xValues.map((value) => (value === null ? '' : String(value)))

  let xAxis: Record<string, unknown>
  let data: unknown[]
  if (numericX || timeX) {
    xAxis = {
      ...axisBase(xName),
      type: numericX ? 'value' : 'time',
      scale: numericX,
      splitLine: SPLIT_LINE,
    }
    data = xValues
      .map((xValue, index) => [xValue, yValues[index] ?? null])
      .filter(([xValue]) => xValue !== null)
  } else {
    xAxis = {
      ...axisBase(xName),
      type: 'category',
      data: labels,
      boundaryGap: false,
    }
    data = yValues
  }

  return {
    animation: false,
    backgroundColor: chartTokens.background,
    title: {
      text: title,
      subtext: subtitle ?? '',
      left: 12,
      top: 8,
      textStyle: TITLE_STYLE,
      subtextStyle: SUBTITLE_STYLE,
    },
    grid: { left: 58, right: 24, top: 64, bottom: 44, containLabel: true },
    tooltip: {
      trigger: 'axis',
      confine: true,
      axisPointer: { type: 'line' },
    },
    xAxis: xAxis as EChartsOption['xAxis'],
    yAxis: {
      ...axisBase(units ? `${seriesName} (${units})` : seriesName),
      type: 'value',
      scale: true,
      splitLine: SPLIT_LINE,
    } as EChartsOption['yAxis'],
    series: [
      {
        name: units ? `${seriesName} (${units})` : seriesName,
        type: 'line',
        data: data as LineSeriesOption['data'],
        showSymbol: xValues.length <= 60,
        symbol: 'circle',
        symbolSize: 4,
        smooth: false,
        connectNulls: false,
        lineStyle: { width: 2, color: chartTokens.palette[0] },
        itemStyle: { color: chartTokens.palette[0] },
      },
    ],
  }
}

export interface SpatialFieldOptionInput {
  lon: CoordinateValue[]
  lat: CoordinateValue[]
  values: (number | null)[][]
  title: string
  subtitle?: string
  units?: string | null
}

export function countFiniteMatrixValues(
  values: readonly (readonly (number | null)[])[],
): number {
  let count = 0
  for (const row of values) {
    for (const value of row) {
      if (isFiniteNumber(value)) {
        count += 1
      }
    }
  }
  return count
}

function visualMapBase(min: number, max: number) {
  return {
    type: 'continuous' as const,
    min,
    max: max === min ? min + 1 : max,
    dimension: 2,
    calculable: true,
    orient: 'vertical' as const,
    right: 8,
    top: 'middle',
    text: ['高', '低'],
    textStyle: { color: chartTokens.label, fontSize: 11 },
    inRange: { color: VISUAL_MAP_COLORS },
  }
}

export function buildSpatialFieldOption({
  lon,
  lat,
  values,
  title,
  subtitle,
  units,
}: SpatialFieldOptionInput): EChartsOption {
  const points: [number, number, number][] = []
  let minimum = Number.POSITIVE_INFINITY
  let maximum = Number.NEGATIVE_INFINITY
  lat.forEach((latValue, latIndex) => {
    if (!isFiniteNumber(latValue)) {
      return
    }
    lon.forEach((lonValue, lonIndex) => {
      if (!isFiniteNumber(lonValue)) {
        return
      }
      const value = values[latIndex]?.[lonIndex]
      if (!isFiniteNumber(value)) {
        return
      }
      points.push([lonValue, latValue, value])
      minimum = Math.min(minimum, value)
      maximum = Math.max(maximum, value)
    })
  })
  if (points.length === 0) {
    minimum = 0
    maximum = 1
  }

  return {
    animation: false,
    backgroundColor: chartTokens.background,
    title: {
      text: title,
      subtext: subtitle ?? '',
      left: 12,
      top: 8,
      textStyle: TITLE_STYLE,
      subtextStyle: SUBTITLE_STYLE,
    },
    grid: { left: 64, right: 88, top: 66, bottom: 48, containLabel: true },
    tooltip: {
      trigger: 'item',
      confine: true,
      formatter: (params: unknown) => {
        const value = isRecord(params) ? params.value : null
        if (!Array.isArray(value) || value.length < 3) {
          return title
        }
        return [
          title,
          `lon: ${formatNumberValue(value[0])}`,
          `lat: ${formatNumberValue(value[1])}`,
          `value: ${formatNumberValue(value[2])}${units ? ` ${units}` : ''}`,
        ].join('<br/>')
      },
    },
    xAxis: {
      ...axisBase('lon'),
      type: 'value',
      scale: true,
      splitLine: SPLIT_LINE,
    } as EChartsOption['xAxis'],
    yAxis: {
      ...axisBase('lat'),
      type: 'value',
      scale: true,
      splitLine: SPLIT_LINE,
    } as EChartsOption['yAxis'],
    visualMap: visualMapBase(minimum, maximum) as EChartsOption['visualMap'],
    series: [
      {
        name: title,
        type: 'scatter',
        data: points,
        symbolSize: 11,
        itemStyle: {
          borderColor: colors.background,
          borderWidth: 0.5,
        },
        emphasis: { scale: 1.2 },
      },
    ],
  }
}

export interface MatrixFieldOptionInput {
  xValues: CoordinateValue[]
  yValues: CoordinateValue[]
  /** 行对应 yValues、列对应 xValues。 */
  values: (number | null)[][]
  xName: string
  yName: string
  title: string
  subtitle?: string
  units?: string | null
}

export function buildMatrixFieldOption({
  xValues,
  yValues,
  values,
  xName,
  yName,
  title,
  subtitle,
  units,
}: MatrixFieldOptionInput): EChartsOption {
  const xLabels = xValues.map((value) => (value === null ? '' : String(value)))
  const yLabels = yValues.map((value) => (value === null ? '' : String(value)))
  const points: [number, number, number][] = []
  let minimum = Number.POSITIVE_INFINITY
  let maximum = Number.NEGATIVE_INFINITY
  yValues.forEach((_, yIndex) => {
    xValues.forEach((__, xIndex) => {
      const value = values[yIndex]?.[xIndex]
      if (!isFiniteNumber(value)) {
        return
      }
      points.push([xIndex, yIndex, value])
      minimum = Math.min(minimum, value)
      maximum = Math.max(maximum, value)
    })
  })
  if (points.length === 0) {
    minimum = 0
    maximum = 1
  }

  return {
    animation: false,
    backgroundColor: chartTokens.background,
    title: {
      text: title,
      subtext: subtitle ?? '',
      left: 12,
      top: 8,
      textStyle: TITLE_STYLE,
      subtextStyle: SUBTITLE_STYLE,
    },
    grid: { left: 68, right: 88, top: 66, bottom: 56, containLabel: true },
    tooltip: {
      trigger: 'item',
      confine: true,
      formatter: (params: unknown) => {
        const value = isRecord(params) ? params.value : null
        if (!Array.isArray(value) || value.length < 3) {
          return title
        }
        const xLabel = xLabels[Number(value[0])] ?? String(value[0])
        const yLabel = yLabels[Number(value[1])] ?? String(value[1])
        return [
          title,
          `${xName}: ${xLabel}`,
          `${yName}: ${yLabel}`,
          `value: ${formatNumberValue(value[2])}${units ? ` ${units}` : ''}`,
        ].join('<br/>')
      },
    },
    xAxis: {
      ...axisBase(xName),
      type: 'category',
      data: xLabels,
      splitArea: { show: false },
      axisLabel: { ...AXIS_LABEL, interval: 'auto', rotate: xLabels.length > 10 ? 30 : 0 },
    } as EChartsOption['xAxis'],
    yAxis: {
      ...axisBase(yName),
      type: 'category',
      data: yLabels,
      splitArea: { show: false },
    } as EChartsOption['yAxis'],
    visualMap: visualMapBase(minimum, maximum) as EChartsOption['visualMap'],
    series: [
      {
        name: title,
        type: 'heatmap',
        data: points,
        itemStyle: {
          borderColor: colors.background,
          borderWidth: 0.5,
        },
      },
    ],
  }
}
