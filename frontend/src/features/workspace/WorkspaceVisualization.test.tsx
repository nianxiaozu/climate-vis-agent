import { act, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { createMemoryRouter, RouterProvider } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import type { DatasetMetadata } from '../../api/types'

const mocks = vi.hoisted(() => ({
  getApiHealth: vi.fn(),
  getDatasetList: vi.fn(),
  getDatasetMetadata: vi.fn(),
  getVariableData: vi.fn(),
  getClimatology: vi.fn(),
  getRegionalMean: vi.fn(),
  uploadDataset: vi.fn(),
  downloadDatasetFile: vi.fn(),
  deleteDataset: vi.fn(),
}))

vi.mock('../../api/client', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../api/client')>()
  return { ...actual, ...mocks }
})

const chartMocks = vi.hoisted(() => {
  const chart = {
    setOption: vi.fn(),
    resize: vi.fn(),
    dispose: vi.fn(),
    clear: vi.fn(),
  }
  return { chart, init: vi.fn(() => chart) }
})

vi.mock('echarts/core', () => ({ init: chartMocks.init, use: vi.fn() }))
vi.mock('echarts/charts', () => ({
  LineChart: {},
  ScatterChart: {},
  HeatmapChart: {},
}))
vi.mock('echarts/components', () => ({
  GridComponent: {},
  TitleComponent: {},
  TooltipComponent: {},
  VisualMapComponent: {},
}))
vi.mock('echarts/renderers', () => ({ CanvasRenderer: {} }))

import { ApiError } from '../../api/client'
import { appRoutes } from '../../router'

const DATASET_ID = 'a'.repeat(32)
const DATASET_ITEM = { dataset_id: DATASET_ID, filename: 'climate3d.nc' }

const BASE_METADATA: DatasetMetadata = {
  filename: 'climate3d.nc',
  dimensions: { year: 2, latitude: 2, longitude: 2 },
  variables: [
    {
      name: 'temperature',
      dimensions: ['year', 'latitude', 'longitude'],
      shape: [2, 2, 2],
      dtype: 'float64',
      attributes: { units: 'K', long_name: 'Temperature' },
    },
  ],
  coordinates: [],
  attributes: {},
}

const CLIMATOLOGY = {
  lat: [10, 20],
  lon: [100, 110],
  values: [
    [1, 2],
    [3, 4],
  ],
  time_count: 2,
  units: 'K',
  long_name: 'Temperature',
  cache_hit: false,
  cache_key: 'abcdef0123456789abcdef0123456789',
}

const REGIONAL = {
  time: [2000, 2001],
  values: [2, 4],
  overall_mean: 3,
  units: 'K',
  long_name: 'Temperature',
  climatology_cache_hit: true,
  cache_hit: false,
}

function renderAtWorkspace() {
  const router = createMemoryRouter(appRoutes, {
    initialEntries: ['/workspace'],
  })
  return { router, ...render(<RouterProvider router={router} />) }
}

async function chooseVariable(
  user: ReturnType<typeof userEvent.setup>,
  name: string,
) {
  const select = screen.getByRole('combobox', { name: '变量选择' })
  await user.click(select)
  const options = await screen.findAllByText(name, {
    selector: '.ant-select-item-option-content',
  })
  await user.click(options[options.length - 1])
}

async function openDataset(
  user: ReturnType<typeof userEvent.setup>,
  variableName: string,
) {
  renderAtWorkspace()
  await screen.findByText('API 在线')
  await user.click(
    await screen.findByRole('button', { name: /climate3d\.nc/ }),
  )
  await screen.findByText(variableName)
  await chooseVariable(user, variableName)
}

beforeEach(() => {
  mocks.getApiHealth.mockReset().mockResolvedValue({ status: 'ok' })
  mocks.getDatasetList.mockReset().mockResolvedValue([DATASET_ITEM])
  mocks.getDatasetMetadata.mockReset().mockResolvedValue(BASE_METADATA)
  mocks.getVariableData.mockReset()
  mocks.getClimatology.mockReset()
  mocks.getRegionalMean.mockReset()
  mocks.uploadDataset.mockReset()
  mocks.downloadDatasetFile.mockReset()
  mocks.deleteDataset.mockReset().mockResolvedValue(undefined)
  chartMocks.init.mockClear()
  chartMocks.chart.setOption.mockClear()
  chartMocks.chart.resize.mockClear()
  chartMocks.chart.dispose.mockClear()
  chartMocks.chart.clear.mockClear()
})

describe('workspace ECharts views with real API requests', () => {
  it('keeps the variable, mapping and range while refreshing the current dataset', async () => {
    const user = userEvent.setup()
    await openDataset(user, 'temperature')
    await user.type(screen.getByLabelText('时间范围起始'), '2000')
    await user.type(screen.getByLabelText('时间范围结束'), '2001')

    let complete!: (metadata: DatasetMetadata) => void
    mocks.getDatasetMetadata.mockReturnValueOnce(
      new Promise<DatasetMetadata>((resolve) => { complete = resolve }),
    )
    await user.click(screen.getByRole('button', { name: '刷新结构' }))
    await screen.findByText('正在读取数据集结构')
    await act(async () => complete({ ...BASE_METADATA }))
    expect(await screen.findByLabelText('时间范围起始')).toHaveValue('2000')

    mocks.getRegionalMean.mockResolvedValue(REGIONAL)
    await user.click(screen.getByRole('tab', { name: '图表视图' }))
    await waitFor(() => expect(mocks.getRegionalMean).toHaveBeenCalledWith(
      DATASET_ID,
      {
        variable: 'temperature',
        dimensions: { time: 'year', lat: 'latitude', lon: 'longitude' },
        time_range: [2000, 2001],
      },
      expect.any(AbortSignal),
    ))
  })

  it('ignores a late response after a map request is superseded', async () => {
    const user = userEvent.setup()
    let finishOld!: (data: typeof CLIMATOLOGY) => void
    mocks.getClimatology
      .mockReturnValueOnce(new Promise<typeof CLIMATOLOGY>((resolve) => { finishOld = resolve }))
      .mockResolvedValue(CLIMATOLOGY)
    await openDataset(user, 'temperature')
    await user.click(screen.getByRole('tab', { name: '地图视图' }))
    await screen.findByText('正在计算气候态空间场…')
    const signal = mocks.getClimatology.mock.calls[0][2] as AbortSignal
    await user.type(screen.getByLabelText('时间范围起始'), '2000')
    await user.type(screen.getByLabelText('时间范围结束'), '2001')
    expect(signal.aborted).toBe(true)
    await screen.findByText(/时间步 2/)
    await act(async () => finishOld({ ...CLIMATOLOGY, time_count: 99 }))
    expect(screen.queryByText(/时间步 99/)).not.toBeInTheDocument()
    expect(screen.getByText(/时间步 2/)).toBeInTheDocument()
  })

  it('draws a 1D variable series via variable-data and does not offer a map view', async () => {
    const user = userEvent.setup()
    mocks.getDatasetMetadata.mockResolvedValue({
      ...BASE_METADATA,
      dimensions: { year: 3 },
      variables: [
        {
          name: 'yearly',
          dimensions: ['year'],
          shape: [3],
          dtype: 'float64',
          attributes: { units: 'K', long_name: 'Yearly series' },
        },
      ],
      coordinates: [],
    })
    mocks.getVariableData.mockResolvedValue({
      variable: 'yearly',
      dimensions: { time: 'year' },
      dims: ['year'],
      coordinates: { year: [2000, 2001, 2002] },
      values: [1, 2, 3],
      units: 'K',
      long_name: 'Yearly series',
      shape: [3],
      cache_hit: false,
      year: [2000, 2001, 2002],
    })

    await openDataset(user, 'yearly')
    await user.click(screen.getByRole('button', { name: '数据功能菜单' }))
    const dataMenu = await screen.findByRole('menu')
    const seriesItem = within(dataMenu).getByRole('menuitem', {
      name: /提取序列/,
    })
    expect(seriesItem).not.toHaveAttribute('aria-disabled', 'true')
    await user.click(seriesItem)

    expect(
      await screen.findByRole('img', { name: '一维变量序列 ECharts 图' }),
    ).toBeInTheDocument()
    expect(screen.getByRole('tab', { name: '图表视图' })).toHaveAttribute(
      'aria-selected',
      'true',
    )
    expect(mocks.getVariableData).toHaveBeenCalledWith(
      DATASET_ID,
      {
        variable: 'yearly',
        dimensions: { time: 'year', lat: null, lon: null },
      },
      expect.any(AbortSignal),
    )
    expect(mocks.getClimatology).not.toHaveBeenCalled()
    expect(mocks.getRegionalMean).not.toHaveBeenCalled()
    const option = chartMocks.chart.setOption.mock.calls.at(-1)?.[0] as {
      series: Array<{ type: string; data: unknown }>
    }
    expect(option.series[0].type).toBe('line')
    expect(option.series[0].data).toEqual([
      [2000, 1],
      [2001, 2],
      [2002, 3],
    ])

    await user.click(screen.getByRole('tab', { name: '地图视图' }))
    expect(
      await screen.findByText('一维变量不提供地图视图'),
    ).toBeInTheDocument()
    expect(mocks.getClimatology).not.toHaveBeenCalled()
  })

  it('auto-maps 3D custom dimensions, draws climatology and regional mean, and refetches when parameters change', async () => {
    const user = userEvent.setup()
    mocks.getClimatology.mockResolvedValue(CLIMATOLOGY)
    mocks.getRegionalMean.mockResolvedValue(REGIONAL)

    await openDataset(user, 'temperature')
    await user.click(screen.getByRole('button', { name: '空间分析功能菜单' }))
    const spatialMenu = await screen.findByRole('menu')
    const climatologyItem = within(spatialMenu).getByRole('menuitem', {
      name: /气候态与区域平均/,
    })
    expect(climatologyItem).not.toHaveAttribute('aria-disabled', 'true')
    await user.click(climatologyItem)

    expect(
      await screen.findByRole('img', { name: '气候态空间场 ECharts 图' }),
    ).toBeInTheDocument()
    expect(screen.getByRole('tab', { name: '地图视图' })).toHaveAttribute(
      'aria-selected',
      'true',
    )
    expect(screen.getByText(/时间步 2/)).toBeInTheDocument()
    expect(mocks.getClimatology).toHaveBeenCalledTimes(1)
    expect(mocks.getClimatology).toHaveBeenCalledWith(
      DATASET_ID,
      {
        variable: 'temperature',
        dimensions: {
          time: 'year',
          lat: 'latitude',
          lon: 'longitude',
        },
      },
      expect.any(AbortSignal),
    )
    const fieldOption = chartMocks.chart.setOption.mock.calls.at(-1)?.[0] as {
      series: Array<{ type: string; data: unknown }>
      visualMap: { min: number; max: number }
    }
    expect(fieldOption.series[0].type).toBe('scatter')
    expect(fieldOption.visualMap.min).toBe(1)
    expect(fieldOption.visualMap.max).toBe(4)

    const startInput = screen.getByLabelText('时间范围起始')
    const endInput = screen.getByLabelText('时间范围结束')
    await user.type(startInput, '2000')
    await user.type(endInput, '2001')

    await waitFor(() => expect(mocks.getClimatology).toHaveBeenCalledTimes(2))
    expect(mocks.getClimatology).toHaveBeenLastCalledWith(
      DATASET_ID,
      expect.objectContaining({
        variable: 'temperature',
        time_range: [2000, 2001],
      }),
      expect.any(AbortSignal),
    )

    await user.click(screen.getByRole('tab', { name: '图表视图' }))
    expect(
      await screen.findByRole('img', { name: '区域平均序列 ECharts 图' }),
    ).toBeInTheDocument()
    expect(mocks.getRegionalMean).toHaveBeenCalledWith(
      DATASET_ID,
      expect.objectContaining({
        variable: 'temperature',
        time_range: [2000, 2001],
        dimensions: {
          time: 'year',
          lat: 'latitude',
          lon: 'longitude',
        },
      }),
      expect.any(AbortSignal),
    )
    const lineOption = chartMocks.chart.setOption.mock.calls.at(-1)?.[0] as {
      series: Array<{ type: string; data: unknown }>
    }
    expect(lineOption.series[0].type).toBe('line')
    expect(lineOption.series[0].data).toEqual([
      [2000, 2],
      [2001, 4],
    ])
  })

  it('shows backend error and retries the failed chart request', async () => {
    const user = userEvent.setup()
    mocks.getClimatology
      .mockRejectedValueOnce(
        new ApiError('范围参数无效。', {
          status: 422,
          code: 'INVALID_RANGE',
        }),
      )
      .mockResolvedValueOnce(CLIMATOLOGY)

    await openDataset(user, 'temperature')
    await user.click(screen.getByRole('tab', { name: '地图视图' }))

    expect(await screen.findByText('范围参数无效。')).toBeInTheDocument()
    expect(screen.getByText('INVALID_RANGE')).toBeInTheDocument()
    expect(
      screen.queryByRole('img', { name: '气候态空间场 ECharts 图' }),
    ).not.toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: '重试' }))

    expect(
      await screen.findByRole('img', { name: '气候态空间场 ECharts 图' }),
    ).toBeInTheDocument()
    expect(mocks.getClimatology).toHaveBeenCalledTimes(2)
  })

  it('draws a 2D lat/lon spatial field and computes an average series with reduce_dims', async () => {
    const user = userEvent.setup()
    mocks.getDatasetMetadata.mockResolvedValue({
      ...BASE_METADATA,
      dimensions: { latitude: 2, longitude: 2 },
      variables: [
        {
          name: 'temperature_2d',
          dimensions: ['latitude', 'longitude'],
          shape: [2, 2],
          dtype: 'float64',
          attributes: { units: 'K', long_name: 'Surface field' },
        },
      ],
    })
    mocks.getVariableData
      .mockResolvedValueOnce({
        variable: 'temperature_2d',
        dimensions: { time: null, lat: 'latitude', lon: 'longitude' },
        dims: ['latitude', 'longitude'],
        coordinates: {
          latitude: [10, 20],
          longitude: [100, 110],
        },
        values: [
          [1, 2],
          [3, 4],
        ],
        units: 'K',
        long_name: 'Surface field',
        shape: [2, 2],
        cache_hit: false,
      })
      .mockResolvedValueOnce({
        variable: 'temperature_2d',
        dimensions: { time: null, lat: 'latitude', lon: 'longitude' },
        dims: ['longitude'],
        coordinates: { longitude: [100, 110] },
        values: [2, 4],
        units: 'K',
        long_name: 'Surface field',
        shape: [2],
        cache_hit: true,
      })

    await openDataset(user, 'temperature_2d')
    await user.click(screen.getByRole('tab', { name: '分析视图' }))

    expect(
      await screen.findByRole('img', { name: '二维空间场 ECharts 图' }),
    ).toBeInTheDocument()
    expect(mocks.getVariableData).toHaveBeenCalledWith(
      DATASET_ID,
      {
        variable: 'temperature_2d',
        dimensions: { time: null, lat: 'latitude', lon: 'longitude' },
      },
      expect.any(AbortSignal),
    )
    const fieldOption = chartMocks.chart.setOption.mock.calls.at(-1)?.[0] as {
      series: Array<{ type: string; data: unknown }>
    }
    expect(fieldOption.series[0].type).toBe('scatter')
    expect(fieldOption.series[0].data).toEqual([
      [100, 10, 1],
      [110, 10, 2],
      [100, 20, 3],
      [110, 20, 4],
    ])

    const averageSelect = screen.getByRole('combobox', {
      name: '平均维度选择',
    })
    await user.click(averageSelect)
    const option = await screen.findByText('latitude', {
      selector: '.ant-select-item-option-content',
    })
    await user.click(option)
    await user.click(
      screen.getByRole('button', { name: '计算平均序列' }),
    )

    expect(
      await screen.findByRole('img', { name: '平均序列 ECharts 图' }),
    ).toBeInTheDocument()
    expect(mocks.getVariableData).toHaveBeenCalledTimes(2)
    expect(mocks.getVariableData).toHaveBeenLastCalledWith(
      DATASET_ID,
      {
        variable: 'temperature_2d',
        dimensions: { time: null, lat: 'latitude', lon: 'longitude' },
        reduce_dims: ['latitude'],
      },
      expect.any(AbortSignal),
    )
    const averageOption = chartMocks.chart.setOption.mock.calls.at(-1)?.[0] as {
      series: Array<{ type: string; data: unknown }>
    }
    expect(averageOption.series[0].type).toBe('line')
    expect(averageOption.series[0].data).toEqual([
      [100, 2],
      [110, 4],
    ])
  })

  it('shows manual mapping controls for unknown 3D dimensions and requests after mapping', async () => {
    const user = userEvent.setup()
    mocks.getDatasetMetadata.mockResolvedValue({
      ...BASE_METADATA,
      dimensions: { a: 2, b: 2, c: 2 },
      variables: [
        {
          name: 'mystery',
          dimensions: ['a', 'b', 'c'],
          shape: [2, 2, 2],
          dtype: 'float64',
          attributes: { units: 'K', long_name: 'Mystery field' },
        },
      ],
    })
    mocks.getClimatology.mockResolvedValue(CLIMATOLOGY)

    await openDataset(user, 'mystery')
    await user.click(screen.getByRole('tab', { name: '地图视图' }))

    expect(
      await screen.findByText('请完成维度角色映射'),
    ).toBeInTheDocument()
    expect(mocks.getClimatology).not.toHaveBeenCalled()

    const chooseRole = async (role: 'time' | 'lat' | 'lon', dimension: string) => {
      const combobox = screen.getByRole('combobox', {
        name: `${role} 角色维度`,
      })
      await user.click(combobox)
      const options = await screen.findAllByText(dimension, {
        selector: '.ant-select-item-option-content',
      })
      await user.click(options[options.length - 1])
    }
    await chooseRole('time', 'a')
    await chooseRole('lat', 'b')
    await chooseRole('lon', 'c')

    expect(
      await screen.findByRole('img', { name: '气候态空间场 ECharts 图' }),
    ).toBeInTheDocument()
    expect(mocks.getClimatology).toHaveBeenCalledWith(
      DATASET_ID,
      {
        variable: 'mystery',
        dimensions: { time: 'a', lat: 'b', lon: 'c' },
      },
      expect.any(AbortSignal),
    )
  })
})
