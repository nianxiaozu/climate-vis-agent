import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { createMemoryRouter, RouterProvider } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import type { DatasetMetadata, VariableMetadata } from '../../api/types'

const mocks = vi.hoisted(() => ({
  getApiHealth: vi.fn(),
  getDatasetList: vi.fn(),
  getDatasetMetadata: vi.fn(),
  getDimensionMapping: vi.fn(),
  getVariableData: vi.fn(),
  getSpatialField: vi.fn(),
  getSpatialAnalysis: vi.fn(),
  getRegionalMean: vi.fn(),
  getEmd: vi.fn(),
  getPowerSpectrum: vi.fn(),
  getWavelet: vi.fn(),
  getPeriod: vi.fn(),
  getSummary: vi.fn(),
  previewPreprocess: vi.fn(),
  savePreprocess: vi.fn(),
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
  baseline_time_range: null as [number, number] | null,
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

async function renderAtWorkspace() {
  const router = createMemoryRouter(appRoutes, {
    initialEntries: ['/workspace'],
  })
  await waitFor(() => expect(router.state.initialized).toBe(true))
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

async function selectDataFeature(
  user: ReturnType<typeof userEvent.setup>,
  name: string,
) {
  await user.click(screen.getByRole('button', { name: '数据功能菜单' }))
  const menu = await screen.findByRole('menu')
  await user.click(within(menu).getByRole('menuitem', { name }))
}

async function openDataset(
  user: ReturnType<typeof userEvent.setup>,
  variableName: string,
) {
  await renderAtWorkspace()
  await screen.findByText('API 在线')
  await user.click(
    await screen.findByRole('button', { name: /climate3d\.nc/ }),
  )
  await screen.findAllByText(variableName)
  await chooseVariable(user, variableName)
}

beforeEach(() => {
  mocks.getApiHealth.mockReset().mockResolvedValue({ status: 'ok' })
  mocks.getDatasetList.mockReset().mockResolvedValue([DATASET_ITEM])
  mocks.getDatasetMetadata.mockReset().mockResolvedValue(BASE_METADATA)
  mocks.getDimensionMapping.mockReset().mockResolvedValue({ dimensions: null })
  mocks.getVariableData.mockReset()
  mocks.getSpatialField.mockReset()
  mocks.getSpatialAnalysis.mockReset()
  mocks.getRegionalMean.mockReset()
  mocks.getEmd.mockReset()
  mocks.getPowerSpectrum.mockReset()
  mocks.getWavelet.mockReset()
  mocks.getPeriod.mockReset()
  mocks.getSummary.mockReset()
  mocks.previewPreprocess.mockReset()
  mocks.savePreprocess.mockReset()
  mocks.uploadDataset.mockReset()
  mocks.downloadDatasetFile.mockReset()
  mocks.deleteDataset.mockReset().mockResolvedValue(undefined)
  chartMocks.init.mockClear()
  chartMocks.chart.setOption.mockClear()
  chartMocks.chart.resize.mockClear()
  chartMocks.chart.dispose.mockClear()
  chartMocks.chart.clear.mockClear()
})

describe('spatial analysis workspace', () => {
  const time = [2000, 2001, 2002, 2003]
  const response = {
    variable: 'temperature', reference_variable: null, lat: [10, 20], lon: [100, 110], time,
    time_unit: 'year', coefficient_units: 'K', significance_level: 0.05,
    pattern_correlation: null, paired_cells: null, cache_hit: false, cache_key: 'spatial',
  }
  const field = {
    values: [[1, 2], [3, 4]], units: null, significant: null,
    coefficients: null, explained_variance: null, explained_variance_ratio: null,
  }
  const selection = {
    variable: 'temperature', dimensions: { time: 'year', lat: 'latitude', lon: 'longitude' },
  }

  async function openAnalysis(user: ReturnType<typeof userEvent.setup>, name: string) {
    await user.click(screen.getByRole('button', { name: '空间分析功能菜单' }))
    await user.click(within(await screen.findByRole('menu')).getByRole('menuitem', { name }))
  }

  it('plots every EOF with its time coefficients and a shared adjustable color scale', async () => {
    const user = userEvent.setup()
    mocks.getSpatialAnalysis.mockResolvedValue({
      ...response, method: 'eof',
      layers: [
        { ...field, key: 'eof-1', label: 'EOF 1', coefficients: [1, -2, 1, 0], explained_variance: 4, explained_variance_ratio: 0.8 },
        { ...field, key: 'eof-2', label: 'EOF 2', values: [[-5, -2], [0, 3]], coefficients: [0, 2, -1, -1], explained_variance: 1, explained_variance_ratio: 0.2 },
        { ...field, key: 'eof-3', label: 'EOF 3', values: [[0, 4], [7, 9]], coefficients: [1, -1, 1, -1], explained_variance: 0, explained_variance_ratio: 0 },
      ],
    })
    await openDataset(user, 'temperature')
    await openAnalysis(user, 'EOF 分解')
    await user.click(screen.getByRole('button', { name: /运行分析/ }))
    const gallery = within(await screen.findByRole('region', { name: 'EOF 空间模态' }))
    const panels = gallery.getAllByRole('article')
    expect(panels).toHaveLength(3)
    for (const [index, panel] of panels.entries()) {
      const mode = `EOF ${index + 1}`
      expect(within(panel).getByRole('img', { name: `${mode}等值图` })).toBeVisible()
      expect(within(panel).getByRole('img', { name: `${mode} 时间系数` })).toBeVisible()
      expect(within(panel).getByRole('button', { name: `导出 ${mode} 时间系数` })).toBeVisible()
    }
    const filenames: string[] = []
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) {
      filenames.push(this.download)
    })
    const blobs = vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:chart')
    await user.click(within(panels[1]).getByRole('button', { name: '导出 EOF 2等值图' }))
    await user.click(await screen.findByRole('menuitem', { name: '导出为 CSV' }))
    expect(filenames).toEqual(['temperature-EOF 2.csv'])
    const csv = blobs.mock.lastCall?.[0]
    if (!(csv instanceof Blob)) throw new Error('Missing CSV export')
    expect(await csv.text()).toBe('lat,lon,eof-2\r\n10,100,-5\r\n10,110,-2\r\n20,100,0\r\n20,110,3\r\n')
    await user.click(screen.getByRole('button', { name: '一键导出 EOF 分解结果' }))
    const bulkMenu = within(await screen.findByRole('menu', { name: '一键导出 EOF 分解结果' }))
    expect(bulkMenu.getByRole('menuitem', { name: '导出到工作区' })).toBeInTheDocument()
    await user.click(bulkMenu.getByRole('menuitem', { name: '导出为 NetCDF' }))
    expect(filenames).toEqual(['temperature-EOF 2.csv', 'temperature-EOF-分解.nc'])
    const netcdf = blobs.mock.lastCall?.[0]
    if (!(netcdf instanceof Blob)) throw new Error('Missing EOF export')
    const bytes = await netcdf.arrayBuffer()
    expect(new Uint8Array(bytes, 0, 4)).toEqual(new Uint8Array([67, 68, 70, 1]))
    expect(new TextDecoder().decode(bytes)).toContain('explained_variance_ratio')
    expect(within(panels[1]).getByText('解释方差 1（20%）')).toBeVisible()
    const colorbar = screen.getByLabelText('色标', { exact: true })
    expect(within(colorbar).getByText('-5', { exact: true })).toBeVisible()
    expect(within(colorbar).getByText('9', { exact: true })).toBeVisible()
    const controls = within(screen.getByRole('form', { name: '空间场绘图设置' }))
    await user.type(controls.getByLabelText('色标上限'), '10')
    await user.click(controls.getByRole('button', { name: '应用' }))
    expect(within(colorbar).getByText('10', { exact: true })).toBeVisible()
    expect(gallery.getAllByRole('article')).toHaveLength(3)
    expect(mocks.getSpatialAnalysis).toHaveBeenCalledExactlyOnceWith(DATASET_ID, {
      method: 'eof', selection, modes: 3, latitude_weighted: true, significance_level: 0.05,
    }, expect.any(AbortSignal))
  })

  it('keeps the reference series when the target is selected afterwards', async () => {
    const user = userEvent.setup()
    const predictor = { dataset_id: 'b'.repeat(32), filename: 'predictor.nc' }
    mocks.getDatasetList.mockResolvedValue([DATASET_ITEM, predictor])
    mocks.getDatasetMetadata.mockImplementation(async (id: string) => id === DATASET_ID ? {
      ...BASE_METADATA, variables: [...BASE_METADATA.variables, { ...BASE_METADATA.variables[0], name: 'alternative' }],
    } : {
      ...BASE_METADATA, filename: predictor.filename, dimensions: { age: time.length },
      variables: [{ name: 'index', dimensions: ['age'], shape: [time.length], dtype: 'float64', attributes: {} }],
    })
    mocks.getSpatialAnalysis.mockResolvedValue({
      ...response, method: 'lag-correlation', reference_variable: 'index',
      layers: [-1, 0, 1].map((lag) => ({
        ...field, key: `lag-${lag}`, label: `滞后 ${lag < 0 ? '' : '+'}${lag} 步`,
        significant: [[true, false], [false, true]],
      })),
    })
    await renderAtWorkspace()
    await user.click(await screen.findByRole('button', { name: /climate3d\.nc/ }))
    await openAnalysis(user, '空间相关')
    await user.selectOptions(screen.getByLabelText('方法'), 'lag-correlation')
    await user.selectOptions(screen.getByLabelText('参考数据集'), predictor.dataset_id)
    await screen.findByRole('option', { name: 'index' })
    const series = screen.getByLabelText('参考时间序列')
    expect(series).toHaveValue('index')
    expect(series).toBeEnabled()
    expect(screen.getByLabelText('参考时间 (time)').parentElement?.parentElement).toBe(series.parentElement?.parentElement)
    expect(screen.getByRole('button', { name: /运行分析/ })).toBeDisabled()
    await chooseVariable(user, 'temperature')
    await user.click(screen.getByRole('button', { name: /运行分析/ }))
    expect(await screen.findByRole('img', { name: '滞后 +1 步等值图' })).toBeVisible()
    const gallery = within(screen.getByRole('region', { name: '滞后相关图层' }))
    expect(gallery.getAllByRole('img', { name: /滞后.*等值图/ })).toHaveLength(3)
    expect(screen.getByRole('form', { name: '空间场绘图设置' })).toBeVisible()
    expect(screen.getByLabelText('色标', { exact: true })).toBeVisible()
    expect(screen.getByRole('checkbox', { name: /显示显著格点/ })).toBeChecked()
    expect(mocks.getSpatialAnalysis).toHaveBeenCalledExactlyOnceWith(DATASET_ID, {
      method: 'lag-correlation', selection, lags: [-1, 0, 1], significance_level: 0.05,
      reference: { dataset_id: predictor.dataset_id, selection: { variable: 'index', dimensions: { time: 'age', lat: null, lon: null } } },
    }, expect.any(AbortSignal))
  })

  it.each([
    { view: '空间相关', method: 'correlation', key: 'correlation', label: '相关系数' },
    { view: '空间回归', method: 'linear-regression', key: 'slope', label: '回归斜率' },
  ])('keeps the auto-selected reference controls together and enabled in $view', async ({ view, method, key, label }) => {
    const user = userEvent.setup()
    mocks.getSpatialAnalysis.mockResolvedValue({
      ...response, method, reference_variable: 'temperature', layers: [{ ...field, key, label }],
    })
    await renderAtWorkspace()
    await user.click(await screen.findByRole('button', { name: /climate3d\.nc/ }))
    await openAnalysis(user, view)

    const dataset = screen.getByLabelText('参考数据集')
    const series = screen.getByLabelText('参考时间序列')
    const axis = screen.getByLabelText('参考时间 (time)')
    const referenceControls = dataset.parentElement?.parentElement
    expect(series.parentElement?.parentElement).toBe(referenceControls)
    expect(axis.parentElement?.parentElement).toBe(referenceControls)
    expect(series).toHaveValue('temperature')
    expect(axis).toHaveValue('year')
    expect(series).toBeEnabled()
    expect(within(series).getByRole('option')).toHaveTextContent('temperature')
    await user.click(series)
    expect(series).toHaveFocus()
    const runButton = screen.getByRole('button', { name: /运行分析/ })
    await waitFor(() => expect(runButton).toBeEnabled())
    await user.click(runButton)
    await waitFor(() => expect(mocks.getSpatialAnalysis).toHaveBeenCalledWith(DATASET_ID, expect.objectContaining({
      method,
      reference: {
        dataset_id: DATASET_ID,
        selection: {
          variable: 'temperature',
          dimensions: { time: 'year', lat: null, lon: null },
          reduce_dims: ['latitude', 'longitude'],
        },
      },
    }), expect.any(AbortSignal)))
  })

  it('reports no usable reference series for a dataset without a time dimension', async () => {
    const user = userEvent.setup()
    mocks.getDatasetMetadata.mockResolvedValue({
      ...BASE_METADATA,
      dimensions: { region: 2, latitude: 2, longitude: 2 },
      variables: [{
        name: 'region', dimensions: ['region', 'latitude', 'longitude'], shape: [2, 2, 2], dtype: 'float64', attributes: {},
      }],
    })
    await renderAtWorkspace()
    await user.click(await screen.findByRole('button', { name: /climate3d\.nc/ }))
    await openAnalysis(user, '空间相关')

    const series = screen.getByLabelText('参考时间序列')
    expect(series).toBeDisabled()
    expect(within(series).getByRole('option')).toHaveTextContent('无可用的参考时间序列')
    expect(screen.getByRole('button', { name: /运行分析/ })).toBeDisabled()
  })

  it('shows both compared patterns with independently adjustable color scales', async () => {
    const user = userEvent.setup()
    mocks.getDatasetMetadata.mockResolvedValue({
      ...BASE_METADATA,
      variables: [...BASE_METADATA.variables, {
        name: 'baseline', dimensions: ['latitude', 'longitude'], shape: [2, 2], dtype: 'float64', attributes: {},
      }],
    })
    mocks.getSpatialAnalysis.mockResolvedValue({
      ...response, method: 'pattern-correlation', reference_variable: 'baseline', time: [],
      pattern_correlation: 0.75, paired_cells: 4,
      layers: [
        { ...field, key: 'target', label: '目标型态', units: 'K', values: [[-2, 0], [1, 3]] },
        { ...field, key: 'reference', label: '参考型态', units: 'm/s', values: [[-1, 2], [3, 8]] },
      ],
    })

    await openDataset(user, 'temperature')
    await openAnalysis(user, '型态相关')
    await user.selectOptions(screen.getByRole('combobox', { name: '参考空间场' }), 'baseline')
    await user.click(screen.getByRole('button', { name: /运行分析/ }))

    const comparison = within(await screen.findByRole('region', { name: '型态对比' }))
    const [targetPanel, referencePanel] = comparison.getAllByRole('article')
    const target = within(targetPanel)
    const reference = within(referencePanel)
    expect(target.getByRole('img', { name: '目标型态等值图' })).toBeVisible()
    expect(reference.getByRole('img', { name: '参考型态等值图' })).toBeVisible()
    expect(target.getByText('单位 K')).toBeVisible()
    expect(reference.getByText('单位 m/s')).toBeVisible()
    expect(screen.getByText(/型态相关系数 0.75 · 4 个重合有效格点/)).toBeVisible()
    const targetBar = within(target.getByLabelText('色标', { exact: true }))
    const referenceBar = within(reference.getByLabelText('色标', { exact: true }))
    expect(targetBar.getByText('-2')).toBeVisible()
    expect(targetBar.getByText('3')).toBeVisible()
    expect(referenceBar.getByText('-1')).toBeVisible()
    expect(referenceBar.getByText('8')).toBeVisible()
    const targetSettings = within(target.getByRole('form', { name: '空间场绘图设置' }))
    const referenceSettings = within(reference.getByRole('form', { name: '空间场绘图设置' }))
    await user.type(targetSettings.getByLabelText('色标上限'), '10')
    await user.click(targetSettings.getByRole('button', { name: '应用' }))
    expect(targetBar.getByText('10')).toBeVisible()
    expect(referenceBar.getByText('8')).toBeVisible()
    await user.type(referenceSettings.getByLabelText('色标下限'), '-5')
    await user.click(referenceSettings.getByRole('button', { name: '应用' }))
    await user.click(targetSettings.getByRole('button', { name: '重置' }))
    expect(targetBar.getByText('-2')).toBeVisible()
    expect(targetBar.getByText('3')).toBeVisible()
    expect(referenceBar.getByText('-5')).toBeVisible()
    expect(comparison.getAllByRole('img')).toHaveLength(2)
  })
})

describe('time-series analysis workspace', () => {
  const resultBase = {
    variable: 'temperature', time_unit: 'year', sampling_interval: 1,
    sample_count: 64, time_range: [2000.125, 2000.875], cache_hit: false, cache_key: 'analysis',
  }

  async function openAnalysis(user: ReturnType<typeof userEvent.setup>, name: string) {
    await openDataset(user, 'temperature')
    await user.type(screen.getByLabelText('时间范围起始'), '2000')
    await user.type(screen.getByLabelText('时间范围结束'), '2001')
    await user.click(screen.getByRole('button', { name: '时序分析功能菜单' }))
    await user.click(within(await screen.findByRole('menu')).getByRole('menuitem', { name }))
    expect(screen.getByRole('heading', { name, level: 1 })).toBeVisible()
  }

  const selection = {
    variable: 'temperature',
    dimensions: { time: 'year', lat: 'latitude', lon: 'longitude' },
    time_range: [2000, 2001],
  }
  const run = () => screen.getByRole('button', { name: /^(运行|执行)分析$/ })

  it('runs EMD and EEMD with method-specific controls and plots the returned components', async () => {
    const user = userEvent.setup()
    const time = [2000, 2001]
    const result = { ...resultBase, time, unit: 'K', input: [8, 10] }
    mocks.getEmd.mockResolvedValueOnce({
      ...result, method: 'emd', components: { imf0: [-1, 1] }, noise_width: null,
      variance_contributions: { imf0: { original_ratio: 1, normalized_ratio: 1 } },
    }).mockResolvedValueOnce({
      ...result, method: 'eemd', components: { eimf0: [-1, 1], trend: [9, 9] }, noise_width: 0.125,
      variance_contributions: {
        eimf0: { original_ratio: 0.75, normalized_ratio: 0.6 },
        trend: { original_ratio: 0.125, normalized_ratio: 0.1 },
      },
    })
    await openAnalysis(user, 'EMD 分解')

    const method = screen.getByLabelText('分解方法')
    expect(method).toHaveValue('emd')
    expect(screen.queryByLabelText('分解次数 trials')).not.toBeInTheDocument()
    await user.click(run())
    expect(await screen.findByRole('img', { name: 'IMF 1' })).toBeVisible()
    expect(screen.getByRole('img', { name: '原序列' })).toBeVisible()
    expect(chartMocks.chart.setOption).toHaveBeenCalledWith(expect.objectContaining({
      series: [expect.objectContaining({ type: 'bar', data: [100] })],
    }), expect.anything())
    const input = { selection: { ...selection, reduce_dims: ['latitude', 'longitude'] }, missing: 'error' }
    expect(mocks.getEmd).toHaveBeenNthCalledWith(1, DATASET_ID, {
      ...input, method: 'emd', time_step: 'Y', spline_kind: 'cubic', max_imf: -1,
    }, expect.any(AbortSignal))

    await user.selectOptions(method, 'eemd')
    expect(screen.queryByRole('img', { name: 'IMF 1' })).not.toBeInTheDocument()
    expect(screen.getByLabelText('分解次数 trials')).toHaveValue(200)
    const separateTrends = screen.getByLabelText('单独提取趋势 separate_trends')
    expect(separateTrends).not.toBeChecked()
    await user.click(separateTrends)
    await user.selectOptions(screen.getByLabelText('时间单位 time_step'), 'M')
    await user.selectOptions(screen.getByLabelText('样条插值 spline_kind'), 'akima')
    const maxImf = screen.getByLabelText('最大 IMF 数 max_imf')
    fireEvent.change(maxImf, { target: { value: '0' } })
    expect(run()).toBeDisabled()
    fireEvent.change(maxImf, { target: { value: '1' } })
    await user.click(run())

    const trendChart = await screen.findByRole('img', { name: '独立趋势' })
    const varianceChart = screen.getByRole('img', { name: '方差贡献柱状图' })
    expect(trendChart).toBeVisible()
    expect(varianceChart.compareDocumentPosition(screen.getByRole('img', { name: '原序列' }))).toBe(Node.DOCUMENT_POSITION_FOLLOWING)
    expect(varianceChart.compareDocumentPosition(trendChart)).toBe(Node.DOCUMENT_POSITION_FOLLOWING)
    const imf = within(screen.getByRole('article', { name: 'eIMF 1' }))
    expect(imf.getByText('原始方差占比 75%')).toBeVisible()
    expect(imf.getByText('归一化方差占比 60%')).toBeVisible()
    const trend = within(screen.getByRole('article', { name: '独立趋势' }))
    expect(trend.getByText('原始方差占比 12.5%')).toBeVisible()
    expect(trend.getByText('归一化方差占比 10%')).toBeVisible()
    expect(screen.getByRole('img', { name: 'eIMF 1' })).toBeVisible()
    expect(screen.getByText('噪声宽度 0.125')).toBeVisible()
    expect(mocks.getEmd).toHaveBeenNthCalledWith(2, DATASET_ID, {
      ...input, method: 'eemd', time_step: 'M', spline_kind: 'akima', max_imf: 1,
      trials: 200, separate_trends: true, noise_width: null, noise_seed: null,
    }, expect.any(AbortSignal))
    expect(chartMocks.chart.setOption).toHaveBeenCalledWith(expect.objectContaining({
      xAxis: expect.objectContaining({ data: ['eIMF 1', '独立趋势'] }),
      yAxis: expect.objectContaining({ nameTextStyle: expect.objectContaining({ align: 'left' }) }),
      series: [expect.objectContaining({ type: 'bar', data: [60, 10] })],
    }), expect.anything())
    expect(chartMocks.chart.setOption).toHaveBeenLastCalledWith(expect.objectContaining({
      series: [expect.objectContaining({ data: [[2000, 9], [2001, 9]] })],
    }), expect.anything())

    const exported = { dataset_id: 'b'.repeat(32), filename: 'temperature-EEMD-分解.nc' }
    mocks.uploadDataset.mockResolvedValue(exported)
    mocks.getDatasetList.mockResolvedValue([DATASET_ITEM, exported])
    await user.click(screen.getByRole('button', { name: '一键导出 EEMD 分解结果' }))
    await user.click(await screen.findByRole('menuitem', { name: '导出到工作区' }))
    expect(await screen.findByText(`已导出到工作区 · ${exported.filename}`)).toBeVisible()
    expect(await screen.findByRole('button', { name: /temperature-EEMD-分解\.nc/ })).toBeVisible()
    expect(screen.getByRole('button', { name: /climate3d\.nc/ })).toHaveAttribute('aria-pressed', 'true')
    const file: unknown = mocks.uploadDataset.mock.lastCall?.[0]
    if (!(file instanceof File)) throw new Error('Missing workspace export')
    expect(file.name).toBe(exported.filename)
    const contents = new TextDecoder().decode(await file.arrayBuffer())
    for (const name of ['input', 'eimf0', 'trend', 'original_ratio', 'normalized_ratio']) {
      expect(contents).toContain(name)
    }
  })

  it('runs descriptive statistics on the selected and reduced time series', async () => {
    const user = userEvent.setup()
    mocks.getSummary.mockResolvedValue({
      ...resultBase, sample_count: 3, unit: 'K', total_count: 3, valid_count: 2, missing_count: 1,
      mean: 2, std: 1.414214, variance: 2, minimum: 1, maximum: 3, range: 2, skewness: null, kurtosis: null,
      quantiles: { '0.5': 2 }, histogram: { edges: [1, 2, 3], counts: [1, 1] },
    })
    await openAnalysis(user, '描述统计')
    const bins = screen.getByLabelText('直方图分箱数')
    const quantiles = screen.getByLabelText('分位数（0–1，逗号分隔）')
    fireEvent.change(bins, { target: { value: '201' } })
    expect(run()).toBeDisabled()
    fireEvent.change(bins, { target: { value: '2' } })
    fireEvent.change(quantiles, { target: { value: '1.5' } })
    expect(run()).toBeDisabled()
    fireEvent.change(quantiles, { target: { value: '0.5' } })
    await user.click(run())
    expect(await screen.findByRole('img', { name: '样本分布直方图' })).toBeVisible()
    expect(screen.getByRole('row', { name: '缺测样本数 1' })).toBeVisible()
    expect(screen.getByRole('row', { name: '偏度 —' })).toBeVisible()
    expect(within(screen.getByRole('table', { name: '分位数' })).getByRole('row', { name: '0.5 2' })).toBeVisible()
    expect(mocks.getSummary).toHaveBeenCalledExactlyOnceWith(DATASET_ID, {
      selection: { ...selection, reduce_dims: ['latitude', 'longitude'] }, bins: 2, quantiles: [0.5],
    }, expect.any(AbortSignal))
    expect(chartMocks.chart.setOption).toHaveBeenLastCalledWith(expect.objectContaining({
      xAxis: expect.objectContaining({ data: ['[1, 2)', '[2, 3]'] }),
      series: [expect.objectContaining({ type: 'bar', data: [1, 1] })],
    }), expect.anything())
    const exported = { dataset_id: 'b'.repeat(32), filename: 'temperature-直方图.nc' }
    mocks.uploadDataset.mockResolvedValue(exported)
    mocks.getDatasetList.mockResolvedValue([DATASET_ITEM, exported])
    await user.click(screen.getByRole('button', { name: '导出 样本分布直方图' }))
    await user.click(await screen.findByRole('menuitem', { name: '导出到工作区' }))
    expect(await screen.findByText(`已导出到工作区 · ${exported.filename}`)).toBeVisible()
    expect(mocks.uploadDataset).toHaveBeenCalledExactlyOnceWith(
      expect.objectContaining({ name: exported.filename, type: 'application/x-netcdf' }),
    )
    fireEvent.change(bins, { target: { value: '3' } })
    expect(screen.queryByRole('img', { name: '样本分布直方图' })).not.toBeInTheDocument()
  })

  it('uses the existing selection for REDFIT and lets users inspect a pointwise spectrum', async () => {
    const user = userEvent.setup()
    mocks.getPowerSpectrum.mockResolvedValueOnce({
      ...resultBase, method: 'redfit', freq: [1/16, 1/10, 1/8, 1/6, 1/5], power: [1, 20, 1, 7, 2], dims: ['freq'],
      coordinates: {}, mctest: true, thresholds: { '90': [4, 3, 2, 7, 1], '95': [5, 4, 3, 8, 2], '99': [6, 5, 4, 9, 3] },
    }).mockResolvedValueOnce({
      ...resultBase, method: 'periodogram', freq: [0.0625, 0.1, 0.2], power: [[[1, 2, 3], [3, 4, 1]], [[5, 6, 1], [7, 18, 8]]],
      dims: ['latitude', 'longitude', 'freq'],
      coordinates: { latitude: [10, 20], longitude: [100, 110], freq: [0.0625, 0.1, 0.2] },
      significance: null, significance_level: null,
      mctest: false, thresholds: {
        '90': [[[1, 2, 3], [2, 3, 4]], [[3, 4, 5], [4, 5, 6]]],
        '95': [[[2, 3, 4], [3, 4, 5]], [[4, 5, 6], [5, 6, 7]]],
        '99': [[[3, 4, 5], [4, 5, 6]], [[5, 6, 7], [6, 7, 8]]],
      },
    })

    await openAnalysis(user, '功率谱')
    expect(mocks.getPowerSpectrum).not.toHaveBeenCalled()
    await user.selectOptions(screen.getByLabelText('功率谱方法'), 'redfit')
    await user.selectOptions(screen.getByLabelText('显著性检验'), 'mc')
    fireEvent.change(screen.getByLabelText('模拟次数 nsim'), { target: { value: '250' } })
    fireEvent.change(screen.getByLabelText('周期下限'), { target: { value: '4.5' } })
    expect(run()).toBeDisabled()
    fireEvent.change(screen.getByLabelText('周期上限'), { target: { value: '20' } })
    fireEvent.change(screen.getByLabelText('频率过采样因子 ofac'), { target: { value: '2' } })
    fireEvent.change(screen.getByLabelText('50% 重叠分段数 n50'), { target: { value: '3' } })
    await user.selectOptions(screen.getByLabelText('窗函数 iwin'), 'hanning')
    await user.selectOptions(screen.getByLabelText('缺测处理'), 'drop')
    await user.click(run())
    expect(await screen.findByRole('img', { name: '功率谱图' })).toBeVisible()
    expect(screen.getByText(/实际分析时间范围 2000\.125 – 2000\.875/)).toBeVisible()
    expect(mocks.getPowerSpectrum).toHaveBeenNthCalledWith(1, DATASET_ID, {
      selection: { ...selection, reduce_dims: ['latitude', 'longitude'] },
      method: 'redfit', missing: 'drop', mctest: true, nsim: 250,
      period_range: [4.5, 20], ofac: 2, n50: 3, iwin: 'hanning',
    }, expect.any(AbortSignal))
    expect(chartMocks.chart.setOption).toHaveBeenLastCalledWith(expect.objectContaining({
      xAxis: expect.objectContaining({ type: 'value', name: '周期（年）', min: 4.5, max: 20 }),
      series: [
        expect.objectContaining({ data: [[5, 2], [6, 7], [8, 1], [10, 20], [16, 1]], markPoint: expect.objectContaining({
          data: [{ name: '1', coord: [6, 7] }, { name: '2', coord: [10, 20] }],
        }) }),
        expect.objectContaining({ name: '90% 显著性阈值', data: [[5, 1], [6, 7], [8, 2], [10, 3], [16, 4]], itemStyle: { color: '#ef8989' } }),
        expect.objectContaining({ name: '95% 显著性阈值', data: [[5, 2], [6, 8], [8, 3], [10, 4], [16, 5]], itemStyle: { color: '#dc4444' } }),
        expect.objectContaining({ name: '99% 显著性阈值', data: [[5, 3], [6, 9], [8, 4], [10, 5], [16, 6]], itemStyle: { color: '#991b1b' } }),
      ],
    }), expect.anything())
    const table = screen.getByRole('table', { name: '显著性峰值' })
    expect(within(table).getByRole('row', { name: '1 6 7 90% 7' })).toBeVisible()
    expect(within(table).getByRole('row', { name: '2 10 20 99% 5' })).toBeVisible()
    const linearSeries = chartMocks.chart.setOption.mock.lastCall?.[0].series
    await user.selectOptions(screen.getByLabelText('横坐标刻度'), 'log')
    expect(chartMocks.chart.setOption).toHaveBeenLastCalledWith(expect.objectContaining({
      xAxis: expect.objectContaining({ type: 'log', name: '周期（年）' }), series: linearSeries,
    }), expect.anything())
    expect(mocks.getPowerSpectrum).toHaveBeenCalledTimes(1)

    await user.selectOptions(screen.getByLabelText('功率谱方法'), 'periodogram')
    expect(screen.queryByRole('img', { name: '功率谱图' })).not.toBeInTheDocument()
    await user.selectOptions(screen.getByLabelText('序列处理'), 'pointwise')
    await user.selectOptions(screen.getByLabelText('显著性检验'), 'chi2')
    await user.click(run())
    expect(await screen.findByRole('img', { name: '功率谱图' })).toBeVisible()
    expect(mocks.getPowerSpectrum).toHaveBeenNthCalledWith(2, DATASET_ID, {
      selection, method: 'periodogram', missing: 'error', mctest: false, nsim: 1000,
      period_range: [4.5, 20], ofac: 2, n50: 3, iwin: 'hanning',
    }, expect.any(AbortSignal))
    expect(screen.getByText('所选周期范围内未检出达到 90% 阈值的局部峰。')).toBeVisible()
    await user.selectOptions(screen.getByLabelText('latitude'), '1')
    await user.selectOptions(screen.getByLabelText('longitude'), '1')
    expect(chartMocks.chart.setOption).toHaveBeenLastCalledWith(expect.objectContaining({
      series: [
        expect.objectContaining({ data: [[5, 8], [10, 18], [16, 7]], markPoint: expect.objectContaining({ data: [{ name: '1', coord: [10, 18] }] }) }),
        expect.objectContaining({ data: [[5, 6], [10, 5], [16, 4]] }),
        expect.objectContaining({ data: [[5, 7], [10, 6], [16, 5]] }),
        expect.objectContaining({ data: [[5, 8], [10, 7], [16, 6]] }),
      ],
    }), expect.anything())
    expect(screen.getByRole('row', { name: '1 10 18 99% 7' })).toBeVisible()
    expect(mocks.getPowerSpectrum).toHaveBeenCalledTimes(2)
  })

  const wavelet = {
    ...resultBase, time_unit: 'month', mother: 'morlet', significance_level: 0.95,
    time_range: ['2000-01-30T00:00:00', '2000-03-30T00:00:00'],
    time: ['2000-01-30T00:00:00', '2000-02-30T00:00:00', '2000-03-30T00:00:00'],
    period: [2, 4, 8], power: [[1, 2, 3], [4, 5, 6], [7, 8, 9]],
    significance: [[2, 0.5, 2], [2, 2, 2], [2, 2, 2]], coi: [0, 5, 0], lag1: 0.2,
  }

  it('renders the wavelet and its global spectrum with independent significance displays', async () => {
    const user = userEvent.setup()
    mocks.getWavelet.mockResolvedValue({ ...wavelet, global_ws: [9, 18, 12], global_signif: [10, 10, 10] })
    await openAnalysis(user, '小波分析')
    await user.click(run())
    const heatmap = await screen.findByRole('img', { name: '小波功率热力图与影响锥' })
    const globalSpectrum = screen.getByRole('img', { name: '全局小波谱图' })
    expect(heatmap).toBeVisible()
    expect(screen.getByText(/实际分析时间范围 2000-01-30T00:00:00 – 2000-03-30T00:00:00/)).toBeVisible()
    expect(globalSpectrum).toBeVisible()
    expect(heatmap.compareDocumentPosition(globalSpectrum)).toBe(Node.DOCUMENT_POSITION_FOLLOWING)
    expect(screen.getByText('全局显著性阈值（95%）')).toBeVisible()
    expect(screen.getByText('显著区边界（95%）')).toBeVisible()
    expect(mocks.getWavelet).toHaveBeenCalledExactlyOnceWith(DATASET_ID, {
      selection: { ...selection, reduce_dims: ['latitude', 'longitude'] }, missing: 'error', significance_level: 0.95,
      mother: 'morlet', dj: 0.25, pad: 1, period_range: null,
    }, expect.any(AbortSignal))
    expect(chartMocks.chart.setOption).toHaveBeenCalledWith(expect.objectContaining({
      xAxis: expect.objectContaining({ data: ['2000-01-30', '2000-02-30', '2000-03-30'] }),
      series: [expect.objectContaining({ type: 'heatmap', data: expect.arrayContaining([[1, 1, 5]]) }),
        expect.objectContaining({ type: 'line', yAxisIndex: 1, data: expect.arrayContaining([[1, 5]]) }),
        expect.objectContaining({ type: 'line', silent: true }),
        expect.objectContaining({ type: 'custom', silent: true })],
    }), expect.anything())
    expect(chartMocks.chart.setOption).toHaveBeenLastCalledWith(expect.objectContaining({
      xAxis: expect.objectContaining({ name: '周期（月）', type: 'value' }),
      series: [expect.objectContaining({ type: 'line', data: [[2, 9], [4, 18], [8, 12]], markPoint: expect.objectContaining({
        data: [{ name: '1', coord: [4, 18] }],
      }) }), expect.objectContaining({ name: '全局显著性阈值（95%）', lineStyle: expect.objectContaining({ color: '#dc4444' }) })],
    }), expect.anything())
    const scale = within(screen.getByRole('region', { name: '全局小波谱' })).getByLabelText('横坐标刻度')
    expect(globalSpectrum.compareDocumentPosition(scale)).toBe(Node.DOCUMENT_POSITION_FOLLOWING)
    expect(screen.getByRole('row', { name: '1 4 18 95% 10' })).toBeVisible()
    const fullOutline = chartMocks.chart.setOption.mock.calls.find(([option]) => option.series[0].type === 'heatmap')?.[0].series[3]
    const geometry = { coordSys: { x: 10, y: 20, width: 30, height: 30 } }
    expect(fullOutline.renderItem(geometry)).toMatchObject({
      shape: { pathData: 'M10 50L20 50M30 50L40 50M20 40L30 40M10 20L40 20M10 50L10 20M20 50L20 40M30 50L30 40M40 50L40 20' },
      style: { stroke: '#ff2525', lineWidth: 2, fill: 'none' },
    })

    await user.selectOptions(scale, 'log')
    expect(chartMocks.chart.setOption).toHaveBeenLastCalledWith(expect.objectContaining({
      xAxis: expect.objectContaining({ type: 'log', name: '周期（月）' }),
    }), expect.anything())
    await user.click(screen.getByRole('checkbox', { name: /仅显示影响锥内显著区/ }))
    expect(chartMocks.chart.setOption).toHaveBeenLastCalledWith(expect.objectContaining({
      series: [expect.objectContaining({ data: [[1, 1, 5]] }), expect.objectContaining({ type: 'line' }),
        expect.objectContaining({ type: 'line', silent: true }), expect.objectContaining({ type: 'custom' })],
    }), expect.anything())
    const filteredOutline = chartMocks.chart.setOption.mock.lastCall?.[0].series[3]
    expect(filteredOutline.renderItem(geometry).shape.pathData).toBe('M20 40L30 40M20 30L30 30M20 40L20 30M30 40L30 30')
    expect(mocks.getWavelet).toHaveBeenCalledTimes(1)
    expect(screen.getByRole('img', { name: '全局小波谱图' })).toBe(globalSpectrum)
  })

  it.each([[0.9, '#ef8989'], [0.99, '#991b1b']] as const)('uses the %s wavelet threshold for the global curve, legend and in-range peaks', async (level, color) => {
    const user = userEvent.setup()
    const percent = level * 100
    const thresholdLabel = `全局显著性阈值（${percent}%）`
    const period = [2, 4, 8, 16, 32, 64]
    mocks.getWavelet.mockResolvedValue({
      ...wavelet, significance_level: level, period,
      power: [...wavelet.power, ...wavelet.power], significance: [...wavelet.significance, ...wavelet.significance],
      global_ws: [0, 5, 0, 8, 0, 0], global_signif: [3, 3, 3, 3, 3, 3],
    })
    await openAnalysis(user, '小波分析')
    await user.selectOptions(screen.getByLabelText('置信水平'), String(level))
    fireEvent.change(screen.getByLabelText('周期下限'), { target: { value: '2' } })
    fireEvent.change(screen.getByLabelText('周期上限'), { target: { value: '10' } })
    await user.click(run())

    expect((await screen.findByText(thresholdLabel)).firstElementChild).toHaveStyle({ color })
    expect(mocks.getWavelet).toHaveBeenCalledWith(DATASET_ID, expect.objectContaining({
      significance_level: level, period_range: [2, 10],
    }), expect.any(AbortSignal))
    expect(chartMocks.chart.setOption).toHaveBeenLastCalledWith(expect.objectContaining({
      xAxis: expect.objectContaining({ min: 2, max: 10 }),
      series: [expect.objectContaining({ markPoint: expect.objectContaining({ data: [{ name: '1', coord: [4, 5] }] }) }),
        expect.objectContaining({ name: thresholdLabel, itemStyle: { color } })],
    }), expect.anything())
    const table = screen.getByRole('table', { name: '显著性峰值' })
    expect(within(table).getAllByRole('row')).toHaveLength(2)
    expect(within(table).getByRole('row', { name: `1 4 5 ${percent}% 3` })).toBeVisible()
  })

  it('blocks fractional bounds and plots global power from a legacy wavelet response', async () => {
    const user = userEvent.setup()
    mocks.getWavelet.mockResolvedValue(wavelet)
    await openAnalysis(user, '小波分析')
    fireEvent.change(screen.getByLabelText('周期下限'), { target: { value: '1.5' } })
    fireEvent.change(screen.getByLabelText('周期上限'), { target: { value: '12' } })
    expect(screen.getByText('周期范围的下限与上限必须为整数。')).toBeVisible()
    expect(run()).toBeDisabled()
    expect(mocks.getWavelet).not.toHaveBeenCalled()

    fireEvent.change(screen.getByLabelText('周期下限'), { target: { value: '2' } })
    await user.click(run())
    expect(await screen.findByRole('img', { name: '全局小波谱图' })).toBeVisible()
    expect(mocks.getWavelet).toHaveBeenCalledOnce()
    expect(mocks.getWavelet).toHaveBeenCalledWith(DATASET_ID, expect.objectContaining({ period_range: [2, 12] }), expect.any(AbortSignal))
    expect(chartMocks.chart.setOption).toHaveBeenLastCalledWith(expect.objectContaining({
      series: [expect.objectContaining({ name: '全局小波功率', data: [[2, 2], [4, 5], [8, 8]] })],
    }), expect.anything())
    expect(screen.getByText('当前响应未提供全局显著性阈值。')).toBeVisible()
  })

  it('uses the target range for both period methods and ignores obsolete results', async () => {
    const user = userEvent.setup()
    let complete!: (value: unknown) => void
    mocks.getPeriod.mockReturnValueOnce(new Promise((resolve) => { complete = resolve }))
      .mockRejectedValueOnce(new ApiError('采样间隔不规则。', { code: 'IRREGULAR_SAMPLING', status: 422 }))
      .mockResolvedValueOnce({
        ...resultBase, method: 'both', period_range: [8.5, 40], significance_level: 0.95,
        peaks: {
          spectral_peak: [{ period: 16, statistic: 40, p_value: 0.015 }],
          autocorrelation: [{ period: 17, statistic: 0.8, p_value: 0.025 }, { period: 34, statistic: 0.7, p_value: 0.04 }],
        },
      })
    await openAnalysis(user, '周期识别')
    expect(screen.queryByLabelText('周期识别方法')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: '执行分析' })).toBeEnabled()
    fireEvent.change(screen.getByLabelText('目标周期下限'), { target: { value: '8.5' } })
    expect(run()).toBeDisabled()
    fireEvent.change(screen.getByLabelText('目标周期上限'), { target: { value: '40' } })
    await user.click(run())
    const signal = mocks.getPeriod.mock.calls[0][2] as AbortSignal
    await user.clear(screen.getByLabelText('时间范围结束'))
    expect(signal.aborted).toBe(true)
    expect(run()).toBeDisabled()
    await act(async () => complete({ ...resultBase, period: 777 }))
    expect(screen.queryByRole('table', { name: '功率谱峰值' })).not.toBeInTheDocument()

    await user.type(screen.getByLabelText('时间范围结束'), '2002')
    expect(mocks.getPeriod).toHaveBeenCalledTimes(1)
    await user.click(run())
    expect(await screen.findByText('IRREGULAR_SAMPLING')).toBeVisible()
    await user.click(screen.getByRole('button', { name: '重试' }))
    const spectralPeaks = await screen.findByRole('table', { name: '功率谱峰值' })
    const autocorrelationPeaks = screen.getByRole('table', { name: '自相关峰值' })
    expect(within(spectralPeaks).getByRole('row', { name: '16 40 0.015' })).toBeVisible()
    expect(within(autocorrelationPeaks).getByRole('row', { name: '17 0.8 0.025' })).toBeVisible()
    expect(within(autocorrelationPeaks).getByRole('row', { name: '34 0.7 0.04' })).toBeVisible()
    expect(screen.getByText('目标周期 8.5 – 40 年 · 置信水平 95%')).toBeVisible()
    expect(screen.getByText(/实际分析时间范围 2000\.125 – 2000\.875/)).toBeVisible()
    expect(mocks.getPeriod).toHaveBeenNthCalledWith(3, DATASET_ID, {
      selection: { ...selection, time_range: [2000, 2002], reduce_dims: ['latitude', 'longitude'] },
      method: 'both', period_range: [8.5, 40], missing: 'error', significance_level: 0.95,
    }, expect.any(AbortSignal))
  })
})

describe('preprocessing workspace', () => {
  async function openEditor(user: ReturnType<typeof userEvent.setup>) {
    await openDataset(user, 'temperature')
    await user.click(screen.getByRole('button', { name: '数据功能菜单' }))
    await user.click(await screen.findByRole('menuitem', { name: '预处理' }))
    expect(screen.getByRole('heading', { name: '预处理' })).toBeVisible()
  }

  it('sends the optional numeric time step when saving an interpolation pipeline', async () => {
    const user = userEvent.setup()
    mocks.getDatasetMetadata.mockResolvedValue({
      ...BASE_METADATA,
      coordinates: [{ name: 'year', dimensions: ['year'], shape: [2], dtype: 'int64', attributes: {} }],
    })
    await openEditor(user)
    await user.click(screen.getByRole('button', { name: '添加缺测值插值' }))

    const step = screen.getByRole('spinbutton', { name: '时间步长（选填）' })
    const save = () => screen.getByRole('button', { name: '另存为数据集' })
    expect(step).toHaveValue(null)
    expect(save()).toBeEnabled()
    await user.type(step, '0')
    expect(save()).toBeDisabled()
    await user.clear(step)
    await user.type(step, '1')

    const saved = { dataset_id: 'interpolated', filename: 'preprocess_temperature.nc' }
    mocks.savePreprocess.mockResolvedValue(saved)
    mocks.getDatasetList.mockResolvedValue([DATASET_ITEM, saved])
    await user.click(save())
    expect(await screen.findByRole('button', { name: /preprocess_temperature.nc/ })).toBeVisible()
    expect(mocks.savePreprocess).toHaveBeenCalledExactlyOnceWith(DATASET_ID, {
      selection: { variable: 'temperature', dimensions: { time: 'year', lat: 'latitude', lon: 'longitude' } },
      operations: [{ op: 'interp', params: { dim: 'year', method: 'linear', coordinate_step: 1 } }],
    })
  })

  it('saves a reordered pipeline directly, updates the catalog and keeps the source selected', async () => {
    const user = userEvent.setup()
    await openEditor(user)
    await user.click(screen.getByRole('button', { name: '添加标准化' }))
    await user.selectOptions(screen.getByLabelText('标准化方法'), 'minmax')
    expect(screen.queryByLabelText('自由度修正')).not.toBeInTheDocument()
    fireEvent.change(screen.getByLabelText('输出下限'), { target: { value: '-1' } })
    await user.click(screen.getByRole('button', { name: '添加去趋势' }))
    const list = screen.getByRole('region', { name: '处理步骤' })
    const [first, second] = within(list).getAllByRole('listitem')
    const dataTransfer = { setData: vi.fn() }
    fireEvent.dragStart(within(second).getByTitle('拖动调整顺序'), { dataTransfer })
    fireEvent.dragOver(first, { dataTransfer })
    fireEvent.drop(first, { dataTransfer })
    await user.type(screen.getByLabelText('时间范围起始'), '2000')
    await user.type(screen.getByLabelText('时间范围结束'), '2001')

    const saved = { dataset_id: 'derived', filename: 'preprocess_temperature.nc' }
    mocks.savePreprocess.mockResolvedValue(saved)
    mocks.getDatasetList.mockResolvedValue([DATASET_ITEM, saved])
    await user.click(screen.getByRole('button', { name: '另存为数据集' }))
    expect(mocks.savePreprocess).toHaveBeenCalledExactlyOnceWith(DATASET_ID, {
      selection: { variable: 'temperature', dimensions: { time: 'year', lat: 'latitude', lon: 'longitude' }, time_range: [2000, 2001] },
      operations: [
        { op: 'detrend', params: { dim: 'year', order: 1 } },
        { op: 'standardize', params: { dim: 'year', method: 'minmax', feature_range: [-1, 1] } },
      ],
    })
    expect(await screen.findByRole('button', { name: /preprocess_temperature.nc/ })).toBeVisible()
    expect(screen.getByRole('button', { name: /climate3d.nc/ })).toHaveAttribute('aria-pressed', 'true')
    expect(mocks.previewPreprocess).not.toHaveBeenCalled()
    expect(chartMocks.init).not.toHaveBeenCalled()
  })

  it('blocks invalid steps and identifies a failed operation without discarding its card', async () => {
    const user = userEvent.setup()
    await openEditor(user)
    await user.click(screen.getByRole('button', { name: '添加标准化' }))
    await user.selectOptions(screen.getByLabelText('标准化方法'), 'robust')
    fireEvent.change(screen.getByLabelText('下分位数'), { target: { value: '0.9' } })
    expect(screen.getByRole('button', { name: '运行预览' })).toBeDisabled()
    expect(screen.getByRole('button', { name: '另存为数据集' })).toBeDisabled()
    fireEvent.change(screen.getByLabelText('下分位数'), { target: { value: '0.2' } })
    mocks.savePreprocess.mockRejectedValueOnce(new ApiError('请缩小范围。', {
      code: 'PREPROCESS_TOO_LARGE', status: 422, details: { operation_index: 0 },
    }))
    await user.click(screen.getByRole('button', { name: '另存为数据集' }))
    expect(await screen.findByText('第 1 步：请缩小范围。')).toBeVisible()
    expect(screen.getByLabelText('下分位数')).toHaveValue(0.2)
    expect(screen.getByRole('button', { name: '另存为数据集' })).toBeEnabled()
  })

  it('selects target axes from a single spatial dataset and sends their coordinate values', async () => {
    const user = userEvent.setup()
    const grid4d = { dataset_id: 'grid4d', filename: 'target4d.nc' }
    const grid2d = { dataset_id: 'grid2d', filename: 'target2d.nc' }
    const latitudeOnly = { dataset_id: 'series', filename: 'latitude-only.nc' }
    const coordinate = (name: string, size: number, attributes: VariableMetadata['attributes'] = {}) => ({
      name, dimensions: [name], shape: [size], dtype: 'float64', attributes,
    })
    const sourceCoordinates = [coordinate('latitude', 2), coordinate('longitude', 2)]
    const metadata: Record<string, DatasetMetadata> = {
      [DATASET_ID]: { ...BASE_METADATA, coordinates: sourceCoordinates },
      [grid4d.dataset_id]: {
        ...BASE_METADATA,
        dimensions: { year: 2, member: 2, rows: 2, columns: 3 },
        variables: [{
          name: 'grid', dimensions: ['year', 'member', 'rows', 'columns'], shape: [2, 2, 2, 3], dtype: 'float32', attributes: {},
        }],
        coordinates: [
          coordinate('year', 2), coordinate('member', 2),
          coordinate('rows', 2, { standard_name: 'latitude' }),
          coordinate('columns', 3, { units: 'degrees_east' }),
        ],
      },
      [grid2d.dataset_id]: {
        ...BASE_METADATA,
        variables: [{ name: 'field', dimensions: ['latitude', 'longitude'], shape: [2, 2], dtype: 'float64', attributes: {} }],
        coordinates: sourceCoordinates,
      },
      [latitudeOnly.dataset_id]: { ...BASE_METADATA, coordinates: [sourceCoordinates[0]] },
    }
    mocks.getDatasetList.mockResolvedValue([DATASET_ITEM, grid4d, grid2d, latitudeOnly])
    mocks.getDatasetMetadata.mockImplementation(async (id: string) => metadata[id])
    mocks.getVariableData.mockImplementation(async (id, request) => {
      const coordinates = id === grid4d.dataset_id ? { rows: [30, 15], columns: [110, 120, 130] } : { latitude: [10, 20], longitude: [100, 110] }
      return { coordinates: Object.fromEntries(Object.entries(coordinates).filter(([name]) => !request.reduce_dims.includes(name))) }
    })
    mocks.previewPreprocess.mockResolvedValue({
      variable: 'temperature', dims: ['year', 'latitude', 'longitude'], shape: [2, 2, 3], units: 'K',
      coordinates: { year: [2000, 2001], latitude: [30, 15], longitude: [110, 120, 130] },
      values: [[[1, 2, 3], [4, 5, 6]], [[7, 8, 9], [10, 11, 12]]], cache_key: 'regridded',
    })

    await openEditor(user)
    await user.click(screen.getByRole('button', { name: '添加网格插值' }))
    expect(screen.getByRole('combobox', { name: '网格插值方法' })).toBeVisible()
    const datasetSelect = screen.getByRole('combobox', { name: '目标数据集' })
    const latSelect = screen.getByRole('combobox', { name: '目标纬度' })
    const lonSelect = screen.getByRole('combobox', { name: '目标经度' })
    const preview = () => screen.getByRole('button', { name: '运行预览' })
    expect(latSelect).toBeDisabled()
    expect(lonSelect).toBeDisabled()
    await within(datasetSelect).findByRole('option', { name: grid4d.filename })
    expect(within(datasetSelect).queryByRole('option', { name: DATASET_ITEM.filename })).not.toBeInTheDocument()
    expect(within(datasetSelect).queryByRole('option', { name: latitudeOnly.filename })).not.toBeInTheDocument()

    await user.selectOptions(datasetSelect, grid4d.dataset_id)
    expect(within(latSelect).queryByRole('option', { name: 'year (2)' })).not.toBeInTheDocument()
    await user.selectOptions(latSelect, 'rows')
    expect(preview()).toBeDisabled()
    await user.selectOptions(lonSelect, 'columns')
    await waitFor(() => expect(preview()).toBeEnabled())
    expect(mocks.getVariableData).toHaveBeenCalledWith(grid4d.dataset_id, {
      variable: 'grid', dimensions: {}, reduce_dims: ['year', 'member', 'columns'],
    }, expect.any(AbortSignal))
    expect(mocks.getVariableData).toHaveBeenCalledWith(grid4d.dataset_id, {
      variable: 'grid', dimensions: {}, reduce_dims: ['year', 'member', 'rows'],
    }, expect.any(AbortSignal))
    await user.click(preview())
    expect(mocks.previewPreprocess).toHaveBeenCalledExactlyOnceWith(DATASET_ID, expect.objectContaining({
      operations: [{
        op: 'regrid',
        params: { lat_dim: 'latitude', lon_dim: 'longitude', method: 'linear', target_lat: [30, 15], target_lon: [110, 120, 130] },
      }],
    }), expect.any(AbortSignal))
    await screen.findByRole('region', { name: '预处理结果' })

    await user.selectOptions(datasetSelect, grid2d.dataset_id)
    expect(latSelect).toHaveValue('')
    expect(lonSelect).toHaveValue('')
    expect(preview()).toBeDisabled()
    expect(screen.queryByRole('region', { name: '预处理结果' })).not.toBeInTheDocument()
    await user.selectOptions(latSelect, 'latitude')
    await user.selectOptions(lonSelect, 'longitude')
    const save = () => screen.getByRole('button', { name: '另存为数据集' })
    await waitFor(() => expect(save()).toBeEnabled())
    mocks.savePreprocess.mockResolvedValue({ dataset_id: 'regridded', filename: 'regridded.nc' })
    await user.click(save())
    expect(mocks.savePreprocess).toHaveBeenCalledExactlyOnceWith(DATASET_ID, expect.objectContaining({
      operations: [{
        op: 'regrid',
        params: { lat_dim: 'latitude', lon_dim: 'longitude', method: 'linear', target_lat: [10, 20], target_lon: [100, 110] },
      }],
    }))
  })

  it('previews on demand and drops an obsolete result when parameters change', async () => {
    const user = userEvent.setup()
    await openEditor(user)
    await user.click(screen.getByRole('button', { name: '添加标准化' }))
    let complete!: (data: unknown) => void
    mocks.previewPreprocess.mockReturnValueOnce(new Promise((resolve) => { complete = resolve }))
    await user.click(screen.getByRole('button', { name: '运行预览' }))
    const signal = mocks.previewPreprocess.mock.calls[0][2] as AbortSignal
    await user.selectOptions(screen.getByLabelText('标准化方法'), 'mean')
    expect(signal.aborted).toBe(true)
    await act(async () => complete({}))
    expect(screen.queryByRole('region', { name: '预处理结果' })).not.toBeInTheDocument()
    mocks.previewPreprocess.mockResolvedValue({
      variable: 'temperature', dims: ['year', 'latitude', 'longitude'], shape: [2, 2, 2], units: '1',
      coordinates: { year: [2000, 2001], latitude: [10, 20], longitude: [100, 110] },
      values: [[[1, 2], [3, 4]], [[5, 6], [7, 8]]], cache_key: 'preview',
    })
    await user.click(screen.getByRole('button', { name: '运行预览' }))
    const preview = await screen.findByRole('region', { name: '预处理结果' })
    const slice = within(preview).getByRole('spinbutton', { name: /year 切片索引/ })
    fireEvent.change(slice, { target: { value: '1' } })
    expect(within(preview).getByText('2001')).toBeVisible()
    expect(mocks.previewPreprocess).toHaveBeenCalledTimes(2)
    expect(mocks.savePreprocess).not.toHaveBeenCalled()
  })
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
    await selectDataFeature(user, '查看序列')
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
    mocks.getSpatialField
      .mockReturnValueOnce(new Promise<typeof CLIMATOLOGY>((resolve) => { finishOld = resolve }))
      .mockResolvedValue(CLIMATOLOGY)
    await openDataset(user, 'temperature')
    await selectDataFeature(user, '查看空间场')
    await screen.findByText('正在计算气候态空间场…')
    const signal = mocks.getSpatialField.mock.calls[0][2] as AbortSignal
    await user.type(screen.getByLabelText('时间范围起始'), '2000')
    await user.type(screen.getByLabelText('时间范围结束'), '2001')
    expect(signal.aborted).toBe(true)
    await screen.findByText(/时间步 2/)
    await act(async () => finishOld({ ...CLIMATOLOGY, time_count: 99 }))
    expect(screen.queryByText(/时间步 99/)).not.toBeInTheDocument()
    expect(screen.getByText(/时间步 2/)).toBeInTheDocument()
  })

  it.each([false, true])('keeps a 1D variable in the requested view (singleton axis: %s)', async (singleton) => {
    const user = userEvent.setup()
    const dims = singleton ? ['year', 'mode'] : ['year']
    const shape = singleton ? [3, 1] : [3]
    mocks.getDatasetMetadata.mockResolvedValue({
      ...BASE_METADATA,
      dimensions: singleton ? { year: 3, mode: 1 } : { year: 3 },
      variables: [
        {
          name: 'yearly',
          dimensions: dims,
          shape,
          dtype: 'float64',
          attributes: { units: 'K', long_name: 'Yearly series' },
        },
      ],
      coordinates: [],
    })
    mocks.getVariableData.mockResolvedValue({
      variable: 'yearly',
      dimensions: { time: 'year' },
      dims,
      coordinates: { year: [2000, 2001, 2002], ...(singleton ? { mode: [1] } : {}) },
      values: singleton ? [[1], [2], [3]] : [1, 2, 3],
      units: 'K',
      long_name: 'Yearly series',
      shape,
      cache_hit: false,
      year: [2000, 2001, 2002],
    })

    await openDataset(user, 'yearly')
    await user.click(screen.getByRole('button', { name: '数据功能菜单' }))
    const dataMenu = await screen.findByRole('menu')
    const seriesItem = within(dataMenu).getByRole('menuitem', {
      name: '查看序列',
    })
    expect(seriesItem).not.toHaveAttribute('aria-disabled', 'true')
    await user.click(seriesItem)

    expect(
      await screen.findByRole('img', { name: '变量序列 ECharts 图' }),
    ).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: '图表视图', level: 1 })).toBeVisible()
    expect(mocks.getVariableData).toHaveBeenCalledWith(
      DATASET_ID,
      {
        variable: 'yearly',
        dimensions: { time: 'year', lat: null, lon: null },
      },
      expect.any(AbortSignal),
    )
    expect(mocks.getSpatialField).not.toHaveBeenCalled()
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

    await selectDataFeature(user, '查看空间场')
    expect(screen.getByRole('heading', { name: '空间场', level: 1 })).toBeVisible()
    expect(screen.getByText('一维数据无法查看空间场')).toBeVisible()
    expect(screen.queryByRole('img', { name: '变量序列 ECharts 图' })).not.toBeInTheDocument()
    expect(mocks.getVariableData).toHaveBeenCalledTimes(1)
    expect(mocks.getSpatialField).not.toHaveBeenCalled()
  })

  it('auto-maps 3D custom dimensions, draws climatology and regional mean, and refetches when parameters change', async () => {
    const user = userEvent.setup()
    mocks.getSpatialField.mockResolvedValue(CLIMATOLOGY)
    mocks.getRegionalMean.mockResolvedValue(REGIONAL)

    await openDataset(user, 'temperature')
    await selectDataFeature(user, '查看空间场')

    expect(
      await screen.findByRole('img', { name: '气候态空间场等值图' }),
    ).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: '空间场', level: 1 })).toBeVisible()
    expect(screen.getByText(/时间步 2/)).toBeInTheDocument()
    expect(mocks.getSpatialField).toHaveBeenCalledTimes(1)
    expect(mocks.getSpatialField).toHaveBeenCalledWith(
      DATASET_ID,
      {
        variable: 'temperature',
        method: 'climatology',
        dimensions: {
          time: 'year',
          lat: 'latitude',
          lon: 'longitude',
        },
      },
      expect.any(AbortSignal),
    )
    const map = screen.getByRole('img', { name: '气候态空间场等值图' })
    expect(map.querySelector('canvas')).toBeInTheDocument()
    expect(map.querySelector('svg path')).toBeInTheDocument()
    const colorbar = screen.getByLabelText('色标')
    expect(colorbar).toHaveTextContent('1')
    expect(colorbar).toHaveTextContent('4')

    const settings = within(screen.getByRole('form', { name: '空间场绘图设置' }))
    const lower = settings.getByRole('textbox', { name: '色标下限' })
    const upper = settings.getByRole('textbox', { name: '色标上限' })
    const levels = settings.getByRole('spinbutton', { name: '色阶数' })
    await user.selectOptions(settings.getByRole('combobox', { name: '色标配色' }), 'Plasma')
    await user.clear(levels)
    await user.type(levels, '3')
    await user.type(lower, '1e-8')
    await user.type(upper, '2')
    await user.click(settings.getByRole('button', { name: '应用' }))
    expect(colorbar).toHaveTextContent('1e-8')
    expect(colorbar.firstElementChild?.children).toHaveLength(3)
    expect(colorbar.firstElementChild?.firstElementChild).toHaveStyle('background-color: #0d0887')
    expect(mocks.getSpatialField).toHaveBeenCalledTimes(1)

    await user.clear(lower)
    await user.type(lower, '3')
    await user.click(settings.getByRole('button', { name: '应用' }))
    expect(settings.getByRole('alert')).toHaveTextContent('色标下限须小于上限')
    expect(colorbar).toHaveTextContent('1e-8')
    await user.click(settings.getByRole('button', { name: '重置' }))
    expect(colorbar).toHaveTextContent('4')
    expect(colorbar.firstElementChild?.children).toHaveLength(16)

    const startInput = screen.getByLabelText('时间范围起始')
    const endInput = screen.getByLabelText('时间范围结束')
    await user.type(startInput, '2000')
    await user.type(endInput, '2001')

    await waitFor(() => expect(mocks.getSpatialField).toHaveBeenCalledTimes(2))
    expect(mocks.getSpatialField).toHaveBeenLastCalledWith(
      DATASET_ID,
      expect.objectContaining({
        variable: 'temperature',
        time_range: [2000, 2001],
      }),
      expect.any(AbortSignal),
    )

    await selectDataFeature(user, '查看序列')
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

  it('switches field types above the map and uses a separate baseline for differences', async () => {
    const user = userEvent.setup()
    let finishStd!: (data: typeof CLIMATOLOGY) => void
    mocks.getSpatialField.mockResolvedValueOnce(CLIMATOLOGY)
      .mockReturnValueOnce(new Promise<typeof CLIMATOLOGY>((resolve) => { finishStd = resolve }))
      .mockResolvedValue({ ...CLIMATOLOGY, values: [[-2, -1], [1, 2]], baseline_time_range: [1990, 1999] })
    await openDataset(user, 'temperature')
    await user.type(screen.getByLabelText('时间范围起始'), '2000')
    await user.type(screen.getByLabelText('时间范围结束'), '2001')
    await user.type(screen.getByLabelText('经度范围最小值'), '100')
    await user.type(screen.getByLabelText('经度范围最大值'), '110')
    await selectDataFeature(user, '查看空间场')

    const map = await screen.findByRole('img', { name: '气候态空间场等值图' })
    const method = screen.getByRole('combobox', { name: '空间场类型' })
    expect(method).toHaveValue('climatology')
    expect(within(map).getByLabelText('色标')).toBeVisible()
    const appearance = screen.getByRole('form', { name: '空间场绘图设置' })
    expect(screen.getByRole('group', { name: '空间场计算' })).toContainElement(method)
    expect(method.compareDocumentPosition(map)).toBe(Node.DOCUMENT_POSITION_FOLLOWING)
    expect(map.compareDocumentPosition(appearance)).toBe(Node.DOCUMENT_POSITION_FOLLOWING)
    await user.selectOptions(method, 'std')
    const selection = {
      variable: 'temperature',
      dimensions: { time: 'year', lat: 'latitude', lon: 'longitude' },
      time_range: [2000, 2001],
      spatial_range: { lon: [100, 110] },
    }
    expect(mocks.getSpatialField).toHaveBeenNthCalledWith(
      2, DATASET_ID, { ...selection, method: 'std' }, expect.any(AbortSignal),
    )
    const stdSignal = mocks.getSpatialField.mock.calls[1][2] as AbortSignal
    await user.selectOptions(method, 'difference')
    expect(stdSignal.aborted).toBe(true)
    const form = within(screen.getByRole('form', { name: '差值场基准时段' }))
    expect(method.closest('label')?.nextElementSibling).toBe(screen.getByRole('form', { name: '差值场基准时段' }))
    const apply = form.getByRole('button', { name: /应用基准/ })
    await user.type(form.getByLabelText('基准时段起始'), '1990')
    await user.click(apply)
    expect(form.getByRole('alert')).toHaveTextContent('基准时段需要同时填写起始与结束值')
    await user.type(form.getByLabelText('基准时段结束'), '1999')
    expect(mocks.getSpatialField).toHaveBeenCalledTimes(2)
    await user.click(apply)
    expect(await screen.findByRole('img', { name: '差值场等值图' })).toBeVisible()
    expect(screen.getByText(/基准时段均值（1990 – 1999）/)).toBeVisible()
    expect(screen.getByLabelText('色标')).toHaveTextContent('-2')
    expect(mocks.getSpatialField).toHaveBeenNthCalledWith(
      3, DATASET_ID, { ...selection, method: 'difference', baseline_time_range: [1990, 1999] }, expect.any(AbortSignal),
    )
    await act(async () => finishStd(CLIMATOLOGY))
    expect(screen.queryByRole('img', { name: '标准差场等值图' })).not.toBeInTheDocument()

    mocks.getSpatialField.mockResolvedValueOnce({ ...CLIMATOLOGY, values: [[0, 1], [2, 3]] })
    await user.selectOptions(method, 'std')
    expect(await screen.findByRole('img', { name: '标准差场等值图' })).toBeVisible()
    expect(screen.queryByRole('form', { name: '差值场基准时段' })).not.toBeInTheDocument()
  })

  it('preserves applied appearance and pending inputs while the map range is reloaded', async () => {
    const user = userEvent.setup()
    mocks.getSpatialField.mockResolvedValue(CLIMATOLOGY)
    await openDataset(user, 'temperature')
    await selectDataFeature(user, '查看空间场')
    await screen.findByRole('img', { name: '气候态空间场等值图' })

    const form = screen.getByRole('form', { name: '空间场绘图设置' })
    const settings = within(form)
    const palette = settings.getByRole('combobox', { name: '色标配色' })
    const levels = settings.getByRole('spinbutton', { name: '色阶数' })
    const lower = settings.getByRole('textbox', { name: '色标下限' })
    const upper = settings.getByRole('textbox', { name: '色标上限' })
    await user.selectOptions(palette, 'Plasma')
    await user.clear(levels)
    await user.type(levels, '3')
    await user.type(lower, '0')
    await user.type(upper, '5')
    await user.click(settings.getByRole('button', { name: '应用' }))
    await user.clear(upper)
    await user.type(upper, '6')

    const ranges = [
      { start: '时间范围起始', end: '时间范围结束', min: '2000', max: '2001', timeCount: 6 },
      { start: '纬度范围最小值', end: '纬度范围最大值', min: '10', max: '20', timeCount: 7 },
    ]
    for (const { start, end, min, max, timeCount } of ranges) {
      let finish!: (data: typeof CLIMATOLOGY) => void
      mocks.getSpatialField.mockReturnValueOnce(
        new Promise<typeof CLIMATOLOGY>((resolve) => { finish = resolve }),
      )
      await user.type(screen.getByLabelText(start), min)
      expect(form).toBeVisible()
      expect(upper).toHaveValue('6')
      await user.type(screen.getByLabelText(end), max)
      await screen.findByText('正在计算气候态空间场…')
      expect(form).toBeVisible()
      expect(lower).toHaveValue('0')

      await act(async () => finish({ ...CLIMATOLOGY, time_count: timeCount, values: [[8, 9], [10, 12]] }))
      expect(await screen.findByText(new RegExp(`时间步 ${timeCount}`))).toBeVisible()
      expect(palette).toHaveValue('Plasma')
      expect(levels).toHaveValue(3)
      expect(upper).toHaveValue('6')
      expect(screen.getByRole('img', { name: '气候态空间场等值图' })).toBeVisible()
      const legend = screen.getByLabelText('色标')
      expect(within(legend).getByText('5', { exact: true })).toBeVisible()
      expect(within(legend).queryByText('6', { exact: true })).not.toBeInTheDocument()
      expect(legend.firstElementChild?.children).toHaveLength(3)
      expect(legend.firstElementChild?.firstElementChild).toHaveStyle('background-color: #0d0887')
    }

    expect(mocks.getSpatialField).toHaveBeenLastCalledWith(
      DATASET_ID,
      expect.objectContaining({ time_range: [2000, 2001], spatial_range: { lat: [10, 20] } }),
      expect.any(AbortSignal),
    )
  })

  it('shows backend error and retries the failed chart request', async () => {
    const user = userEvent.setup()
    mocks.getSpatialField
      .mockRejectedValueOnce(
        new ApiError('范围参数无效。', {
          status: 422,
          code: 'INVALID_RANGE',
        }),
      )
      .mockResolvedValueOnce(CLIMATOLOGY)

    await openDataset(user, 'temperature')
    await selectDataFeature(user, '查看空间场')

    expect(await screen.findByText('范围参数无效。')).toBeInTheDocument()
    expect(screen.getByText('INVALID_RANGE')).toBeInTheDocument()
    expect(
      screen.queryByRole('img', { name: '气候态空间场等值图' }),
    ).not.toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: '重试' }))

    expect(
      await screen.findByRole('img', { name: '气候态空间场等值图' }),
    ).toBeInTheDocument()
    expect(mocks.getSpatialField).toHaveBeenCalledTimes(2)
  })

  it('shows the original 2D field and automatically reduces latitude for the series', async () => {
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
    await selectDataFeature(user, '查看空间场')

    expect(
      await screen.findByRole('img', { name: '二维空间场等值图' }),
    ).toBeInTheDocument()
    expect(screen.queryByRole('combobox', { name: '空间场类型' })).not.toBeInTheDocument()
    expect(mocks.getVariableData).toHaveBeenCalledWith(
      DATASET_ID,
      {
        variable: 'temperature_2d',
        dimensions: { time: null, lat: 'latitude', lon: 'longitude' },
      },
      expect.any(AbortSignal),
    )
    const map = screen.getByRole('img', { name: '二维空间场等值图' })
    expect(map.querySelector('canvas')).toBeInTheDocument()
    expect(map.querySelector('svg path')).toBeInTheDocument()
    expect(within(map).getByLabelText('色标')).toHaveTextContent('1')
    expect(within(map).getByLabelText('色标')).toHaveTextContent('4')

    await selectDataFeature(user, '查看序列')
    expect(await screen.findByRole('img', { name: '变量序列 ECharts 图' })).toBeVisible()
    expect(screen.getByText(/对 latitude 求平均/)).toBeVisible()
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

  it('averages extra dimensions before calculating temporal fields', async () => {
    const user = userEvent.setup()
    const variable = BASE_METADATA.variables[0]
    mocks.getDatasetMetadata.mockResolvedValue({
      ...BASE_METADATA,
      dimensions: { ...BASE_METADATA.dimensions, level: 3 },
      variables: [{
        ...variable,
        dimensions: ['level', ...variable.dimensions],
        shape: [3, ...variable.shape],
      }],
    })
    const dimensions = { time: 'year', lat: 'latitude', lon: 'longitude' }
    mocks.getSpatialField.mockResolvedValueOnce(CLIMATOLOGY)
    mocks.getVariableData.mockResolvedValueOnce({
      variable: variable.name,
      dimensions,
      dims: ['year'],
      coordinates: { year: REGIONAL.time },
      values: REGIONAL.values,
      units: 'K',
      shape: [2],
    })

    await openDataset(user, variable.name)
    await selectDataFeature(user, '查看空间场')
    expect(await screen.findByRole('img', { name: '气候态空间场等值图' })).toBeVisible()
    expect(mocks.getSpatialField).toHaveBeenLastCalledWith(
      DATASET_ID,
      { variable: variable.name, dimensions, method: 'climatology', reduce_dims: ['level'] },
      expect.any(AbortSignal),
    )
    await selectDataFeature(user, '查看序列')
    expect(await screen.findByRole('img', { name: '变量序列 ECharts 图' })).toBeVisible()
    expect(mocks.getVariableData).toHaveBeenLastCalledWith(
      DATASET_ID,
      { variable: variable.name, dimensions, reduce_dims: ['level', 'latitude', 'longitude'] },
      expect.any(AbortSignal),
    )
    expect(mocks.getRegionalMean).not.toHaveBeenCalled()
  })

  it('offers field types when the original time axis has one sample', async () => {
    const user = userEvent.setup()
    const variable = BASE_METADATA.variables[0]
    mocks.getDatasetMetadata.mockResolvedValue({
      ...BASE_METADATA,
      dimensions: { ...BASE_METADATA.dimensions, year: 1 },
      variables: [{ ...variable, shape: [1, ...variable.shape.slice(1)] }],
    })
    mocks.getSpatialField.mockResolvedValue({ ...CLIMATOLOGY, time_count: 1 })

    await openDataset(user, variable.name)
    await selectDataFeature(user, '查看空间场')
    expect(await screen.findByRole('img', { name: '气候态空间场等值图' })).toBeVisible()
    expect(screen.getByRole('combobox', { name: '空间场类型' })).toHaveValue('climatology')
    expect(mocks.getSpatialField).toHaveBeenCalledWith(DATASET_ID, {
      variable: variable.name, dimensions: { time: 'year', lat: 'latitude', lon: 'longitude' }, method: 'climatology',
    }, expect.any(AbortSignal))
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
    mocks.getSpatialField.mockResolvedValue(CLIMATOLOGY)

    await openDataset(user, 'mystery')
    await selectDataFeature(user, '查看空间场')

    const mapView = screen.getByRole('region', { name: '空间场' })
    expect(within(mapView).getByText('请完成维度角色映射')).toBeVisible()
    expect(mocks.getSpatialField).not.toHaveBeenCalled()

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
      await screen.findByRole('img', { name: '气候态空间场等值图' }),
    ).toBeInTheDocument()
    expect(mocks.getSpatialField).toHaveBeenCalledWith(
      DATASET_ID,
      {
        variable: 'mystery',
        dimensions: { time: 'a', lat: 'b', lon: 'c' },
        method: 'climatology',
      },
      expect.any(AbortSignal),
    )
  })
})
