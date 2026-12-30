import { act, render, screen } from '@testing-library/react'
import type { EChartsOption } from 'echarts'
import { afterEach, describe, expect, it, vi } from 'vitest'

const mocks = vi.hoisted(() => {
  const chart = {
    setOption: vi.fn(),
    resize: vi.fn(),
    dispose: vi.fn(),
    clear: vi.fn(),
  }
  return { chart, init: vi.fn(() => chart) }
})

vi.mock('echarts/core', () => ({ init: mocks.init, use: vi.fn() }))
vi.mock('echarts/charts', () => ({
  BarChart: {},
  CustomChart: {},
  LineChart: {},
  ScatterChart: {},
  HeatmapChart: {},
}))
vi.mock('echarts/components', () => ({
  GridComponent: {},
  MarkPointComponent: {},
  TitleComponent: {},
  TooltipComponent: {},
  VisualMapComponent: {},
}))
vi.mock('echarts/renderers', () => ({ CanvasRenderer: {} }))

import { EChartBox } from './EChartBox'

class ObservedResizeObserver {
  static instances: ObservedResizeObserver[] = []
  observed: Element[] = []
  disconnected = false
  private readonly callback: ResizeObserverCallback

  constructor(callback: ResizeObserverCallback) {
    this.callback = callback
    ObservedResizeObserver.instances.push(this)
  }

  observe(element: Element): void {
    this.observed.push(element)
  }

  unobserve(): void {
    return undefined
  }

  disconnect(): void {
    this.disconnected = true
  }

  trigger(): void {
    this.callback([], this as unknown as ResizeObserver)
  }
}

afterEach(() => {
  vi.unstubAllGlobals()
  mocks.init.mockClear()
  mocks.chart.setOption.mockClear()
  mocks.chart.resize.mockClear()
  mocks.chart.dispose.mockClear()
  mocks.chart.clear.mockClear()
  ObservedResizeObserver.instances = []
})

describe('EChartBox', () => {
  it('initializes ECharts, applies options, resizes via ResizeObserver and disposes on unmount', () => {
    vi.stubGlobal('ResizeObserver', ObservedResizeObserver)
    const option1 = { animation: false, series: [] } as EChartsOption
    const option2 = { animation: false, title: { text: 'x' } } as EChartsOption
    const { rerender, unmount } = render(
      <EChartBox option={option1} ariaLabel="测试图表" />,
    )

    const container = screen.getByRole('img', { name: '测试图表' })
    expect(mocks.init).toHaveBeenCalledWith(container)
    expect(mocks.chart.setOption).toHaveBeenCalledWith(option1, {
      notMerge: true,
    })
    expect(ObservedResizeObserver.instances).toHaveLength(1)
    expect(ObservedResizeObserver.instances[0].observed).toEqual([container])

    rerender(<EChartBox option={option2} ariaLabel="测试图表" />)
    expect(mocks.chart.setOption).toHaveBeenLastCalledWith(option2, {
      notMerge: true,
    })

    rerender(<EChartBox option={null} ariaLabel="测试图表" />)
    expect(mocks.chart.clear).toHaveBeenCalled()

    act(() => {
      ObservedResizeObserver.instances[0].trigger()
    })
    expect(mocks.chart.resize).toHaveBeenCalledTimes(1)

    unmount()
    expect(ObservedResizeObserver.instances[0].disconnected).toBe(true)
    expect(mocks.chart.dispose).toHaveBeenCalledTimes(1)
  })
})
