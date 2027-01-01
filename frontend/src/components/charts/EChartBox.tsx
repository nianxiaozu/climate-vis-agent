import { useEffect, useRef, type ReactNode } from 'react'
import { BarChart, CustomChart, LineChart, HeatmapChart } from 'echarts/charts'
import {
  GridComponent,
  MarkPointComponent,
  TooltipComponent,
  VisualMapComponent,
} from 'echarts/components'
import * as echarts from 'echarts/core'
import { CanvasRenderer } from 'echarts/renderers'
import type { EChartsType } from 'echarts/core'
import type { EChartsOption } from 'echarts'

import { ChartExport } from './ChartExport'
import type { ChartData } from './chartData'
import styles from './charts.module.css'

echarts.use([
  BarChart,
  CustomChart,
  LineChart,
  HeatmapChart,
  GridComponent,
  MarkPointComponent,
  TooltipComponent,
  VisualMapComponent,
  CanvasRenderer,
])

interface EChartBoxProps {
  option: EChartsOption | null
  height?: number
  ariaLabel?: string
  exportData?: ChartData
  heading?: ReactNode
  footer?: ReactNode
}

export function EChartBox({
  option,
  height = 320,
  ariaLabel = 'ECharts 图表',
  exportData,
  heading,
  footer,
}: EChartBoxProps) {
  const containerRef = useRef<HTMLDivElement | null>(null)
  const chartRef = useRef<EChartsType | null>(null)

  useEffect(() => {
    const element = containerRef.current
    if (!element) {
      return
    }
    const chart = echarts.init(element)
    chartRef.current = chart
    const observer =
      typeof ResizeObserver === 'function'
        ? new ResizeObserver(() => {
            chart.resize()
          })
        : null
    observer?.observe(element)
    return () => {
      observer?.disconnect()
      chart.dispose()
      if (chartRef.current === chart) {
        chartRef.current = null
      }
    }
  }, [])

  useEffect(() => {
    const chart = chartRef.current
    if (!chart) {
      return
    }
    if (option) {
      chart.setOption(option, { notMerge: true })
    } else {
      chart.clear()
    }
  }, [option])

  return (
    <ChartExport label={ariaLabel} data={option ? exportData : undefined} heading={heading}>
      <div ref={containerRef} className={styles.chartBox} style={{ height }} role="img" aria-label={ariaLabel} />
      {footer}
    </ChartExport>
  )
}
