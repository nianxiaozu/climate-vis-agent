import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { ConfigProvider } from 'antd'
import type { ReactNode } from 'react'
import { createMemoryRouter, RouterProvider } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import type { AgentChatResponse, AgentStreamProgress, DatasetMetadata, SavedDimensionMapping } from '../api/types'

const mocks = vi.hoisted(() => ({
  getApiHealth: vi.fn(),
  getLlmSettings: vi.fn(),
  saveLlmSettings: vi.fn(),
  testLlmConnection: vi.fn(),
  getUserAvatarSelection: vi.fn(),
  uploadUserAvatar: vi.fn(),
  selectUserAvatar: vi.fn(),
  resetUserAvatar: vi.fn(),
  getDatasetList: vi.fn(),
  uploadDataset: vi.fn(),
  getDatasetMetadata: vi.fn(),
  getDimensionMapping: vi.fn(),
  saveDimensionMapping: vi.fn(),
  downloadDatasetFile: vi.fn(),
  deleteDataset: vi.fn(),
  getVariableData: vi.fn(),
  getVariablePreview: vi.fn(),
  getClimatology: vi.fn(),
  getRegionalMean: vi.fn(),
  deleteAgentConversation: vi.fn(),
  getAgentConversations: vi.fn(),
  getAgentConversationHistory: vi.fn(),
}))

const agentSocket = vi.hoisted(() => ({ chat: vi.fn(), resumePlot: vi.fn(), close: vi.fn() }))

vi.mock('../api/agentSocket', () => ({ createAgentSocket: () => agentSocket }))

vi.mock('../api/client', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../api/client')>()
  return { ...actual, ...mocks }
})

vi.mock('../components/charts/EChartBox', () => ({
  EChartBox: ({ ariaLabel, heading }: { ariaLabel: string; heading?: ReactNode }) => <>{heading}<div role="img" aria-label={ariaLabel} /></>,
}))

import { ApiError } from '../api/client'
import { appRoutes } from '../router'

const DATASET_ID = '6fb79df6195c4d58a90c26d20939f0bd'
const CONVERSATION = { id: 'chat-1', title: '第一条会话', updated_at: '2026-12-29T00:00:00Z' }
const OTHER_CONVERSATION = { ...CONVERSATION, id: 'chat-2', title: '第二条会话' }
const GROUP_NAMES = [
  '文件',
  '数据',
  '时序分析',
  '空间分析',
  '对比分析',
]

const METADATA: DatasetMetadata = {
  filename: 'sample_climate.nc',
  dimensions: { lat: 2, time: 2 },
  variables: [
    {
      name: 'temperature',
      dimensions: ['time', 'lat'],
      shape: [2, 2],
      dtype: 'float32',
      attributes: { units: 'K' },
    },
  ],
  coordinates: [
    {
      name: 'lat',
      dimensions: ['lat'],
      shape: [2],
      dtype: 'float64',
      attributes: { units: 'degrees_north' },
    },
    {
      name: 'time',
      dimensions: ['time'],
      shape: [2],
      dtype: 'int64',
      attributes: {},
    },
  ],
  attributes: { title: 'Demo', version: 2 },
}

function netcdfFile(name = 'sample_climate.nc'): File {
  return new File(['synthetic netcdf'], name, {
    type: 'application/x-netcdf',
  })
}

function chooseFile(container: HTMLElement, file: File): void {
  const input = container.querySelector<HTMLInputElement>(
    'input[type="file"]',
  )
  if (!input) {
    throw new Error('The global dataset file input was not rendered.')
  }
  fireEvent.change(input, { target: { files: [file] } })
}

async function renderAt(initialPath = '/workspace') {
  const router = createMemoryRouter(appRoutes, { initialEntries: [initialPath] })
  await waitFor(() => expect(router.state.initialized).toBe(true))
  return {
    router,
    ...render(
      <ConfigProvider theme={{ token: { motion: false } }}>
        <RouterProvider router={router} />
      </ConfigProvider>,
    ),
  }
}

beforeEach(() => {
  sessionStorage.removeItem('agent-active-conversation')
  localStorage.removeItem('workspace-sidebar-panel-height-ratio')
  mocks.getApiHealth.mockReset().mockResolvedValue({ status: 'ok' })
  mocks.getUserAvatarSelection.mockReset().mockResolvedValue({ preset: 1 })
  mocks.uploadUserAvatar.mockReset()
  mocks.selectUserAvatar.mockReset()
  mocks.resetUserAvatar.mockReset()
  mocks.getDatasetList.mockReset().mockResolvedValue([])
  mocks.uploadDataset.mockReset()
  mocks.getDatasetMetadata.mockReset()
  mocks.getDimensionMapping.mockReset().mockResolvedValue({ dimensions: null })
  mocks.saveDimensionMapping.mockReset()
  mocks.downloadDatasetFile.mockReset()
  mocks.deleteDataset.mockReset().mockResolvedValue(undefined)
  mocks.getVariableData.mockReset()
  mocks.getVariablePreview.mockReset()
  mocks.getClimatology.mockReset()
  mocks.getRegionalMean.mockReset()
  agentSocket.chat.mockReset()
  agentSocket.resumePlot.mockReset()
  mocks.deleteAgentConversation.mockReset().mockResolvedValue(undefined)
  mocks.getAgentConversations.mockReset().mockResolvedValue([])
  mocks.getAgentConversationHistory.mockReset().mockResolvedValue({ turns: [], next_before: null })
})

describe('Application shell', () => {
  it('opens the home page at the root and links to both analysis modes', async () => {
    const user = userEvent.setup()
    const { router } = await renderAt('/')

    expect(screen.getByRole('heading', { name: /古气候数据\s*分析与可视化/, level: 1 })).toBeVisible()
    expect(screen.queryByRole('navigation', { name: '功能工具栏' })).not.toBeInTheDocument()
    expect(mocks.getDatasetList).not.toHaveBeenCalled()
    await user.click(screen.getByRole('link', { name: '数据工作台' }))
    expect(await screen.findByRole('heading', { name: '数据视图', level: 1 })).toBeVisible()
    expect(router.state.location.pathname).toBe('/workspace')
    expect(mocks.getDatasetList).toHaveBeenCalledTimes(1)

    await user.click(screen.getByRole('link', { name: 'Climate Vis Agent 首页' }))
    expect(router.state.location.pathname).toBe('/')
    await user.click(screen.getByRole('link', { name: 'Climate Agent' }))
    expect(await screen.findByRole('heading', { name: 'Climate Agent', level: 1 })).toBeVisible()
    expect(router.state.location.pathname).toBe('/chat')
    expect(mocks.getDatasetList).toHaveBeenCalledTimes(1)
  })

  it('opens LLM settings from the home avatar and keeps an existing key on ordinary edits', async () => {
    const user = userEvent.setup()
    const config = { model_name: 'first', base_url: 'https://example.com/v1', has_api_key: true, reasoning_summary: false }
    mocks.getLlmSettings.mockResolvedValue(config)
    mocks.saveLlmSettings.mockResolvedValue({ ...config, model_name: 'second' })
    await renderAt('/')
    const avatar = screen.getByRole('link', { name: '用户设置' })
    expect(avatar.querySelector('img')).toHaveAttribute('src', '/api/v1/settings/avatar')
    fireEvent.error(avatar.querySelector('img')!)
    expect(avatar.querySelector('img')).toHaveAttribute('src', '/user-icon1.svg')
    await user.click(avatar)
    const model = await screen.findByLabelText('模型名称')
    expect(model).toHaveValue('first')
    expect(screen.getByLabelText('API 密钥')).toHaveValue('')
    await user.clear(model)
    await user.type(model, 'second')
    await user.click(screen.getByRole('button', { name: '保存配置' }))
    expect(mocks.saveLlmSettings).toHaveBeenCalledWith({
      model_name: 'second', base_url: config.base_url, reasoning_summary: false,
    })
    expect(await screen.findByText(/已保存，下一条 Agent/)).toBeVisible()
    await user.click(screen.getByRole('link', { name: '返回主页' }))
    expect(screen.getByRole('link', { name: '用户设置' })).toBeVisible()
  })

  it('tests unsaved fields, shows the failure reason and retains the draft on retry', async () => {
    const user = userEvent.setup()
    mocks.saveLlmSettings.mockReset()
    mocks.getLlmSettings.mockResolvedValue({ model_name: 'old', base_url: 'https://example.com/v1', has_api_key: true, reasoning_summary: false })
    mocks.testLlmConnection.mockRejectedValueOnce(new Error('上游 HTTP 401：密钥无效。')).mockResolvedValueOnce({ message: '连接成功' })
    await renderAt('/settings')
    const model = await screen.findByLabelText('模型名称')
    await user.clear(model)
    await user.type(model, 'draft')
    await user.type(screen.getByLabelText('API 密钥'), 'draft-key')
    await user.click(screen.getByRole('switch', { name: '推理摘要' }))
    const test = screen.getByRole('button', { name: '测试连接' })
    await user.click(test)
    expect(await screen.findByText(/连接测试失败.*401/)).toBeVisible()
    expect(mocks.testLlmConnection).toHaveBeenCalledWith({
      model_name: 'draft', base_url: 'https://example.com/v1', api_key: 'draft-key', reasoning_summary: true,
    })
    await user.click(test)
    expect(await screen.findByText('连接成功')).toBeVisible()
    expect(screen.getByLabelText('API 密钥')).toHaveValue('draft-key')
    expect(mocks.saveLlmSettings).not.toHaveBeenCalled()
  })

  it('refreshes the avatar after upload and retains it if a replacement fails', async () => {
    const user = userEvent.setup()
    mocks.getLlmSettings.mockResolvedValue({ model_name: '', base_url: '', has_api_key: false, reasoning_summary: false })
    mocks.getUserAvatarSelection.mockResolvedValueOnce({ preset: 3 }).mockResolvedValue({ preset: null })
    mocks.uploadUserAvatar.mockResolvedValueOnce(undefined).mockRejectedValueOnce(new Error('无法读取图片。'))
    await renderAt('/settings')
    expect(await screen.findByRole('button', { name: '预设头像 3', pressed: true })).toBeVisible()
    const file = new File(['image data'], 'avatar.png', { type: 'image/png' })
    const input = screen.getByLabelText('选择头像图片')
    await user.upload(input, file)
    expect(mocks.uploadUserAvatar).toHaveBeenCalledWith(file)
    expect(await screen.findByText('头像已更新。')).toBeVisible()
    expect(within(screen.getByRole('group', { name: '预设头像' })).queryByRole('button', { pressed: true })).toBeNull()
    const preview = screen.getByRole('img', { name: '当前头像' })
    const updated = preview.getAttribute('src')
    expect(updated).toMatch(/^\/api\/v1\/settings\/avatar\?v=/)
    await user.upload(input, file)
    expect(await screen.findByText('无法读取图片。')).toBeVisible()
    expect(preview).toHaveAttribute('src', updated)
  })

  it('marks the active preset and restores the mark from the saved selection on page load', async () => {
    const user = userEvent.setup()
    mocks.getLlmSettings.mockResolvedValue({ model_name: '', base_url: '', has_api_key: false, reasoning_summary: false })
    let savedPreset = 1
    mocks.getUserAvatarSelection.mockImplementation(async () => ({ preset: savedPreset }))
    mocks.selectUserAvatar.mockImplementation(async (preset: number) => { savedPreset = preset })
    const { unmount } = await renderAt('/settings')

    const presets = within(screen.getByRole('group', { name: '预设头像' })).getAllByRole('button')
    expect(presets.map(button => button.querySelector('img')?.getAttribute('src'))).toEqual([
      '/user-icon1.svg', '/user-icon2.svg', '/user-icon3.svg',
      '/user-icon4.svg', '/user-icon5.svg', '/user-icon6.svg', '/user-icon7.svg',
    ])
    expect(await screen.findByRole('button', { name: '预设头像 1（默认）', pressed: true })).toBeVisible()
    await user.click(screen.getByRole('button', { name: '预设头像 7' }))
    expect(mocks.selectUserAvatar).toHaveBeenCalledWith(7)
    expect(await screen.findByText('头像已更新。')).toBeVisible()
    const selected = screen.getByRole('button', { name: '预设头像 7', pressed: true })
    expect(selected.querySelector('svg')).toBeInTheDocument()
    expect(screen.getAllByRole('button', { pressed: true })).toEqual([selected])

    const updated = screen.getByRole('img', { name: '当前头像' }).getAttribute('src')
    expect(updated).toMatch(/^\/api\/v1\/settings\/avatar\?v=/)
    await user.click(screen.getByRole('link', { name: '返回主页' }))
    expect(screen.getByRole('link', { name: '用户设置' }).querySelector('img')).toHaveAttribute('src', updated)

    unmount()
    await renderAt('/settings')
    expect(await screen.findByRole('button', { name: '预设头像 7', pressed: true })).toBeVisible()
  })

  it('converts an SVG to PNG for upload and rejects an oversized SVG', async () => {
    const user = userEvent.setup()
    const png = new Blob(['converted PNG'], { type: 'image/png' })
    const drawImage = vi.fn()
    vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue({ drawImage } as unknown as CanvasRenderingContext2D)
    const encode = vi.spyOn(HTMLCanvasElement.prototype, 'toBlob').mockImplementation(callback => callback(png))
    const createUrl = vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:avatar-test')
    const revokeUrl = vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => {})
    let width = 1024
    vi.stubGlobal('Image', class {
      naturalWidth = width
      naturalHeight = 64
      async decode() {}
    })
    try {
      mocks.getLlmSettings.mockResolvedValue({ model_name: '', base_url: '', has_api_key: false, reasoning_summary: false })
      mocks.uploadUserAvatar.mockResolvedValue(undefined)
      await renderAt('/settings')
      const input = screen.getByLabelText('选择头像图片')
      const file = new File(['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1024 64"/>'], 'avatar.svg')
      await user.upload(input, file)
      expect(await screen.findByText('头像已更新。')).toBeVisible()
      expect(createUrl).toHaveBeenCalledWith(expect.objectContaining({ type: 'image/svg+xml' }))
      expect(drawImage).toHaveBeenCalledWith(expect.anything(), 0, 0, 1024, 64)
      expect(encode).toHaveBeenCalledWith(expect.any(Function), 'image/png')
      expect(mocks.uploadUserAvatar).toHaveBeenCalledExactlyOnceWith(png)

      width = 1025
      await user.upload(input, file)
      expect(await screen.findByRole('alert')).toHaveTextContent('图片宽度和高度均不能超过 1024 像素。')
      expect(mocks.uploadUserAvatar).toHaveBeenCalledOnce()
      expect(revokeUrl).toHaveBeenCalledTimes(2)
    } finally {
      vi.unstubAllGlobals()
    }
  })

  it('rejects an over-limit image before uploading it', async () => {
    const user = userEvent.setup()
    const close = vi.fn()
    vi.stubGlobal('createImageBitmap', vi.fn().mockResolvedValue({ width: 1024, height: 1025, close }))
    try {
      mocks.getLlmSettings.mockResolvedValue({ model_name: '', base_url: '', has_api_key: false, reasoning_summary: false })
      await renderAt('/settings')
      const file = new File(['image data'], 'avatar.png', { type: 'image/png' })
      await user.upload(screen.getByLabelText('选择头像图片'), file)
      expect(await screen.findByRole('alert')).toHaveTextContent('图片宽度和高度均不能超过 1024 像素。')
      expect(mocks.uploadUserAvatar).not.toHaveBeenCalled()
      expect(close).toHaveBeenCalledOnce()
    } finally {
      vi.unstubAllGlobals()
    }
  })

  it('keeps the avatar on reset failure and refreshes it on the homepage and historical chat turns after reset', async () => {
    const user = userEvent.setup()
    mocks.getLlmSettings.mockResolvedValue({ model_name: '', base_url: '', has_api_key: false, reasoning_summary: false })
    mocks.getUserAvatarSelection.mockResolvedValueOnce({ preset: 5 }).mockResolvedValue({ preset: 1 })
    mocks.getAgentConversations.mockResolvedValue([CONVERSATION])
    mocks.getAgentConversationHistory.mockResolvedValue({
      turns: [{ id: 1, message: '此前的消息', context: {}, response: null, error: { code: 'MODEL_TIMEOUT', message: '超时' } }],
      next_before: null,
    })
    mocks.resetUserAvatar.mockRejectedValueOnce(new Error('无法恢复默认头像。')).mockResolvedValueOnce(undefined)
    await renderAt('/settings')
    expect(await screen.findByRole('button', { name: '预设头像 5', pressed: true })).toBeVisible()
    const reset = screen.getByRole('button', { name: '恢复默认头像' })
    const preview = screen.getByRole('img', { name: '当前头像' })
    const original = preview.getAttribute('src')
    await user.click(reset)
    expect(await screen.findByRole('alert')).toHaveTextContent('无法恢复默认头像。')
    expect(preview).toHaveAttribute('src', original)
    expect(screen.getByRole('button', { name: '预设头像 5', pressed: true })).toBeVisible()
    await user.click(reset)
    expect(await screen.findByText('已恢复默认头像。')).toBeVisible()
    expect(screen.getByRole('button', { name: '预设头像 1（默认）', pressed: true })).toBeVisible()
    const refreshed = preview.getAttribute('src')
    expect(refreshed).not.toBe(original)
    await user.click(screen.getByRole('link', { name: '返回主页' }))
    expect(screen.getByRole('link', { name: '用户设置' }).querySelector('img')).toHaveAttribute('src', refreshed)
    await user.click(screen.getByRole('link', { name: 'Climate Agent' }))
    const message = await screen.findByText('此前的消息')
    expect(message.closest('li')?.querySelector('img')).toHaveAttribute('src', refreshed)
  })

  it('renders the toolbar, workspace sidebar and current view name', async () => {
    await renderAt('/workspace')

    const header = within(screen.getByRole('banner'))
    const brand = header.getByRole('link', { name: 'Climate Vis Agent 首页' })
    const toolbar = header.getByRole('navigation', { name: '功能工具栏' })
    const apiStatus = await header.findByRole('button', { name: 'API 在线，点击重新检查' })
    const agent = header.getByRole('link', { name: 'Climate Agent' })

    expect(brand.compareDocumentPosition(toolbar)).toBe(Node.DOCUMENT_POSITION_FOLLOWING)
    expect(toolbar.compareDocumentPosition(apiStatus)).toBe(Node.DOCUMENT_POSITION_FOLLOWING)
    expect(apiStatus.compareDocumentPosition(agent)).toBe(Node.DOCUMENT_POSITION_FOLLOWING)
    expect(header.queryByText('工作区', { exact: true })).not.toBeInTheDocument()
    expect(header.queryByText('PaleoVis 2.0')).not.toBeInTheDocument()
    expect(
      screen.getByRole('heading', { name: '数据视图', level: 1 }),
    ).toBeInTheDocument()
    expect(agent).toHaveAttribute('href', '/chat')

    for (const groupName of GROUP_NAMES) {
      expect(
        within(toolbar).getByRole('button', { name: `${groupName}功能菜单` }),
      ).toBeInTheDocument()
    }
    expect(within(toolbar).getAllByRole('button')).toHaveLength(GROUP_NAMES.length)

    for (const section of ['数据集目录', '当前数据集', '变量选择', '时间范围', '空间范围']) {
      expect(
        screen.getByRole('heading', { name: section, level: 2 }),
      ).toBeInTheDocument()
    }
    expect(await screen.findByText('尚未上传数据集')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '上传 NetCDF 文件' })).toBeEnabled()
    expect(
      screen.queryByRole('button', { name: '选择 NetCDF 文件' }),
    ).not.toBeInTheDocument()
    expect(
      screen.queryByRole('button', { name: '上传数据集' }),
    ).not.toBeInTheDocument()
    expect(
      screen.queryByRole('button', { name: '下载原文件' }),
    ).not.toBeInTheDocument()

    expect(screen.queryByRole('tablist')).not.toBeInTheDocument()
  })

  it('marks planned toolbar entries as disabled and keeps active entries distinct', async () => {
    const user = userEvent.setup()
    await renderAt('/workspace')
    await screen.findByText('API 在线')

    await user.click(screen.getByRole('button', { name: '文件功能菜单' }))
    const fileMenu = await screen.findByRole('menu')
    const uploadItem = within(fileMenu).getByRole('menuitem', {
      name: /上传数据集/,
    })

    expect(uploadItem).not.toHaveAttribute('aria-disabled', 'true')
    expect(
      within(fileMenu).getByRole('menuitem', { name: /下载原文件/ }),
    ).toHaveAttribute('aria-disabled', 'true')
    expect(
      within(fileMenu).getByRole('menuitem', { name: /删除数据集/ }),
    ).toHaveAttribute('aria-disabled', 'true')

    await user.click(
      screen.getByRole('heading', { name: '数据视图', level: 1 }),
    )
    await user.click(
      screen.getByRole('button', { name: '时序分析功能菜单' }),
    )
    const summaryItem = await screen.findByRole('menuitem', {
      name: /描述统计/,
    })
    expect(summaryItem).toHaveAttribute('aria-disabled', 'true')
    expect(summaryItem).toHaveTextContent(/描述统计/)
    expect(screen.getByRole('menuitem', { name: 'EMD 分解' })).toHaveAttribute('aria-disabled', 'true')
  })

  it('switches toolbar menus on hover after a click and exits on dismissal', async () => {
    const user = userEvent.setup()
    await renderAt('/workspace')
    await screen.findByText('API 在线')
    const file = screen.getByRole('button', { name: '文件功能菜单' })
    const data = screen.getByRole('button', { name: '数据功能菜单' })
    const outside = screen.getByRole('heading', { name: '数据视图', level: 1 })

    await user.hover(file)
    expect(screen.queryByRole('menu')).not.toBeInTheDocument()
    await user.click(file)
    expect(await screen.findByRole('menuitem', { name: '上传数据集' })).toBeInTheDocument()
    expect(file).toHaveAttribute('aria-expanded', 'true')

    await user.hover(data)
    expect(await screen.findByRole('menuitem', { name: '查看数据集结构' })).toBeInTheDocument()
    expect(screen.getAllByRole('menu')).toHaveLength(1)
    expect(file).toHaveAttribute('aria-expanded', 'false')
    expect(data).toHaveAttribute('aria-expanded', 'true')

    await user.hover(outside)
    expect(data).toHaveAttribute('aria-expanded', 'true')
    await user.click(outside)
    expect(data).toHaveAttribute('aria-expanded', 'false')
    await user.hover(file)
    expect(screen.queryByRole('menu')).not.toBeInTheDocument()

    await user.click(file)
    await screen.findByRole('menuitem', { name: '上传数据集' })
    await user.keyboard('{Escape}')
    expect(file).toHaveAttribute('aria-expanded', 'false')
    await user.hover(data)
    expect(screen.queryByRole('menu')).not.toBeInTheDocument()

    await user.click(data)
    await user.click(await screen.findByRole('menuitem', { name: '查看数据集结构' }))
    expect(data).toHaveAttribute('aria-expanded', 'false')
    await user.hover(file)
    expect(screen.queryByRole('menu')).not.toBeInTheDocument()
  })

  it('switches to and from the overflow menu and dismisses it when it disappears', async () => {
    let rowWidth = 180
    const getClientWidth = Object.getOwnPropertyDescriptor(Element.prototype, 'clientWidth')!.get!
    vi.spyOn(Element.prototype, 'clientWidth', 'get').mockImplementation(function (this: Element) {
      return this.firstElementChild?.querySelector('[data-measure-more]')
        ? rowWidth
        : getClientWidth.call(this)
    })
    const getBounds = Element.prototype.getBoundingClientRect
    vi.spyOn(Element.prototype, 'getBoundingClientRect').mockImplementation(function (this: Element) {
      if (this.hasAttribute('data-measure-group')) return new DOMRect(0, 0, 60, 28)
      if (this.hasAttribute('data-measure-more')) return new DOMRect(0, 0, 50, 28)
      return getBounds.call(this)
    })

    const user = userEvent.setup()
    await renderAt('/workspace')
    await screen.findByText('API 在线')
    const file = screen.getByRole('button', { name: '文件功能菜单' })
    const data = screen.getByRole('button', { name: '数据功能菜单' })
    const more = screen.getByRole('button', { name: '更多功能' })

    await user.click(file)
    await user.hover(more)
    expect(await screen.findByRole('menuitem', { name: '描述统计' })).toBeInTheDocument()
    expect(file).toHaveAttribute('aria-expanded', 'false')
    expect(more).toHaveAttribute('aria-expanded', 'true')

    await user.hover(data)
    expect(await screen.findByRole('menuitem', { name: '查看数据集结构' })).toBeInTheDocument()
    expect(more).toHaveAttribute('aria-expanded', 'false')
    await user.hover(more)

    rowWidth = 600
    fireEvent.resize(window)
    expect(screen.queryByRole('button', { name: '更多功能' })).not.toBeInTheDocument()
    await user.hover(file)
    expect(screen.queryByRole('menu')).not.toBeInTheDocument()
  })

  it('keeps direct view links usable and returns to data through the toolbar', async () => {
    const user = userEvent.setup()
    const { router } = await renderAt('/workspace?view=chart')
    await screen.findByText('API 在线')

    expect(screen.getByRole('heading', { name: '图表视图', level: 1 })).toBeVisible()
    const chartView = screen.getByRole('region', { name: '图表视图' })
    expect(within(chartView).getByText('请先选择数据集')).toBeVisible()
    expect(
      screen.queryByRole('img', { name: /ECharts/ }),
    ).not.toBeInTheDocument()
    expect(mocks.getVariableData).not.toHaveBeenCalled()
    expect(mocks.getRegionalMean).not.toHaveBeenCalled()
    await user.click(screen.getByRole('button', { name: '数据功能菜单' }))
    const menu = await screen.findByRole('menu')
    expect(within(menu).getByRole('menuitem', { name: '查看空间场' }))
      .toHaveAttribute('aria-disabled', 'true')
    await user.click(within(menu).getByRole('menuitem', { name: '查看数据集结构' }))
    expect(screen.getByRole('heading', { name: '数据视图', level: 1 })).toBeVisible()
    expect(router.state.location.search).toBe('?view=data')
  })

  it('loads datasets on entry, shows them in the sidebar, and opens the clicked dataset', async () => {
    const user = userEvent.setup()
    const firstDataset = {
      dataset_id: 'a'.repeat(32),
      filename: 'first.nc',
    }
    const secondDataset = {
      dataset_id: DATASET_ID,
      filename: 'sample_climate.nc',
    }
    mocks.getDatasetList.mockReset().mockResolvedValue([
      firstDataset,
      secondDataset,
    ])
    mocks.getDatasetMetadata.mockResolvedValue(METADATA)
    await renderAt('/workspace')

    await waitFor(() => expect(mocks.getDatasetList).toHaveBeenCalledTimes(1))
    expect(
      await screen.findByRole('button', { name: /first\.nc/ }),
    ).toBeInTheDocument()
    const sampleButton = await screen.findByRole('button', {
      name: /sample_climate\.nc/,
    })
    expect(sampleButton).toHaveAttribute('aria-pressed', 'false')
    expect(screen.getByRole('button', { name: '打开已有数据集' })).toBeEnabled()
    expect(mocks.getDatasetMetadata).not.toHaveBeenCalled()

    await user.click(sampleButton)

    expect(await screen.findByText('temperature', { selector: 'strong' })).toBeInTheDocument()
    expect(mocks.getDatasetMetadata).toHaveBeenCalledWith(
      DATASET_ID,
      expect.any(AbortSignal),
    )
    expect(
      screen.getByRole('button', { name: /sample_climate\.nc/ }),
    ).toHaveAttribute('aria-pressed', 'true')
    expect(
      screen.getByRole('button', { name: /first\.nc/ }),
    ).toHaveAttribute('aria-pressed', 'false')
    expect(
      screen.queryByRole('button', { name: '上传数据集' }),
    ).not.toBeInTheDocument()
    expect(
      screen.queryByRole('button', { name: '下载原文件' }),
    ).not.toBeInTheDocument()
  })

  it('fetches coordinate samples on demand and shows them below the coordinate attributes', async () => {
    const user = userEvent.setup()
    const dataset = { dataset_id: DATASET_ID, filename: METADATA.filename }
    mocks.getDatasetList.mockResolvedValue([dataset])
    mocks.getDatasetMetadata.mockResolvedValue(METADATA)
    mocks.getVariableData.mockResolvedValue({
      coordinates: { lat: [0, 1] },
      values: [1, 2],
    })
    await renderAt()
    await user.click(await screen.findByRole('button', { name: /sample_climate\.nc/ }))
    expect(await screen.findByText('xarray.Dataset')).toBeInTheDocument()
    expect(screen.getByText(/Coordinates/)).toBeInTheDocument()
    expect(screen.getByText(/Data variables/)).toBeInTheDocument()
    expect(screen.getByText('Demo')).toBeInTheDocument()
    expect(mocks.getVariableData).not.toHaveBeenCalled()

    await user.click(screen.getByRole('button', { name: 'temperature 属性与大小' }))
    expect(screen.getByText('[4 values with dtype=float32]')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'lat 查看坐标值' }))
    const sample = await screen.findByText('0 1')
    const nextCoordinate = screen.getByText('time', { selector: 'strong' })
    expect(sample.compareDocumentPosition(nextCoordinate)).toBe(Node.DOCUMENT_POSITION_FOLLOWING)
    expect(mocks.getVariableData).toHaveBeenCalledWith(
      DATASET_ID,
      { variable: 'temperature', dimensions: {}, reduce_dims: ['time'] },
      expect.any(AbortSignal),
    )

    await user.click(screen.getByRole('button', { name: 'lat 属性与大小' }))
    const units = screen.getByText('degrees_north', { selector: 'dd' })
    expect(units.compareDocumentPosition(sample)).toBe(Node.DOCUMENT_POSITION_FOLLOWING)
    await user.click(screen.getByRole('button', { name: 'lat 收起坐标值' }))
    expect(screen.queryByText('0 1')).not.toBeInTheDocument()
    expect(units).toBeInTheDocument()
  })

  it('expands a multidimensional data variable preview below its attributes', async () => {
    const user = userEvent.setup()
    const variable = {
      name: 'TS',
      dimensions: ['time', 'lat', 'lon'],
      shape: [10, 1, 2],
      dtype: 'float32',
      attributes: { units: 'K' },
    }
    mocks.getDatasetList.mockResolvedValue([{ dataset_id: DATASET_ID, filename: METADATA.filename }])
    mocks.getDatasetMetadata.mockResolvedValue({ ...METADATA, variables: [variable, ...METADATA.variables] })
    mocks.getVariablePreview.mockResolvedValue({ shape: variable.shape, values: [[[270, 271]], [[290, 291]]] })
    await renderAt()
    await user.click(await screen.findByRole('button', { name: /sample_climate\.nc/ }))

    await user.click(await screen.findByRole('button', { name: 'TS 属性与大小' }))
    expect(mocks.getVariablePreview).not.toHaveBeenCalled()
    await user.click(screen.getByRole('button', { name: 'TS 查看数据' }))

    const preview = await screen.findByText(/shape=\(10, 1, 2\)/)
    const units = screen.getByText('K', { selector: 'dd' })
    const nextVariable = screen.getByText('temperature', { selector: 'strong' })
    expect(preview).toHaveTextContent('[[[270, 271]], …, [[290, 291]]]')
    expect(units.compareDocumentPosition(preview)).toBe(Node.DOCUMENT_POSITION_FOLLOWING)
    expect(preview.compareDocumentPosition(nextVariable)).toBe(Node.DOCUMENT_POSITION_FOLLOWING)
    expect(mocks.getVariablePreview).toHaveBeenCalledExactlyOnceWith(DATASET_ID, 'TS', expect.any(AbortSignal))

    await user.click(screen.getByRole('button', { name: 'TS 收起数据' }))
    expect(preview).not.toBeInTheDocument()
    expect(units).toBeVisible()
  })

  it('opens a searchable existing-dataset picker from 更换文件 and loads the chosen dataset', async () => {
    const user = userEvent.setup()
    const firstDataset = {
      dataset_id: 'a'.repeat(32),
      filename: 'first_dataset.nc',
    }
    const otherMetadata: DatasetMetadata = {
      ...METADATA,
      filename: firstDataset.filename,
      variables: [
        {
          name: 'salinity',
          dimensions: ['time'],
          shape: [2],
          dtype: 'float32',
          attributes: {},
        },
      ],
    }
    mocks.getDatasetList.mockReset().mockResolvedValue([
      firstDataset,
      { dataset_id: DATASET_ID, filename: 'sample_climate.nc' },
    ])
    mocks.getDatasetMetadata.mockImplementation((datasetId: string) =>
      Promise.resolve(
        datasetId === DATASET_ID ? METADATA : otherMetadata,
      ),
    )
    await renderAt('/workspace')

    await user.click(
      await screen.findByRole('button', { name: /sample_climate\.nc/ }),
    )
    expect(await screen.findByText('temperature', { selector: 'strong' })).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: '更换文件' }))

    const dialog = await screen.findByRole('dialog')
    expect(within(dialog).getByText('选择已有数据集')).toBeInTheDocument()
    expect(
      within(dialog).getByRole('button', { name: /sample_climate\.nc/ }),
    ).toHaveAttribute('aria-pressed', 'true')
    const search = within(dialog).getByRole('textbox', {
      name: '搜索已有数据集',
    })

    await user.type(search, 'first')

    expect(
      within(dialog).queryByRole('button', { name: /sample_climate\.nc/ }),
    ).not.toBeInTheDocument()
    expect(
      within(dialog).getByRole('button', { name: /first_dataset\.nc/ }),
    ).toBeInTheDocument()
    await user.click(
      within(dialog).getByRole('button', { name: /first_dataset\.nc/ }),
    )

    expect(await screen.findByText('salinity', { selector: 'strong' })).toBeInTheDocument()
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    expect(screen.getByRole('button', { name: /first_dataset\.nc/ })).toHaveAttribute('aria-pressed', 'true')
    expect(mocks.getDatasetMetadata).toHaveBeenCalledWith(
      firstDataset.dataset_id,
      expect.any(AbortSignal),
    )
    expect(mocks.uploadDataset).not.toHaveBeenCalled()
    expect(
      screen.queryByRole('button', { name: '下载原文件' }),
    ).not.toBeInTheDocument()
  })

  it('opens a searchable dataset catalog and loads the selected file', async () => {
    const user = userEvent.setup()
    mocks.getDatasetList.mockResolvedValue([
      { dataset_id: DATASET_ID, filename: 'sample_climate.nc' },
    ])
    mocks.getDatasetMetadata.mockResolvedValue(METADATA)
    const { router } = await renderAt('/workspace?view=chart')
    await screen.findByRole('button', { name: /sample_climate\.nc/ })

    await user.click(screen.getByRole('button', { name: '数据功能菜单' }))
    const menu = await screen.findByRole('menu')
    const listItem = within(menu).getByRole('menuitem', {
      name: /数据集目录/,
    })
    expect(listItem).not.toHaveAttribute('aria-disabled', 'true')
    await user.click(listItem)

    const dialog = await screen.findByRole('dialog')
    await waitFor(() => expect(within(dialog).getByText('选择已有数据集')).toBeVisible())
    await user.type(within(dialog).getByRole('textbox', { name: '搜索已有数据集' }), 'sample')
    await waitFor(() => expect(mocks.getDatasetList).toHaveBeenCalledTimes(2))
    await user.click(await within(dialog).findByRole('button', { name: /sample_climate\.nc/ }))
    expect(await screen.findByText('xarray.Dataset')).toBeVisible()
    expect(router.state.location.search).toBe('?view=data')
  })

  it('deletes the selected dataset after confirmation, clears selection and refreshes the list', async () => {
    const user = userEvent.setup()
    const dataset = {
      dataset_id: DATASET_ID,
      filename: 'sample_climate.nc',
    }
    mocks.getDatasetList
      .mockReset()
      .mockResolvedValueOnce([dataset])
      .mockResolvedValueOnce([])
    mocks.getDatasetMetadata.mockResolvedValue(METADATA)
    await renderAt('/workspace')

    await user.click(
      await screen.findByRole('button', { name: /sample_climate\.nc/ }),
    )
    expect(await screen.findByText('temperature', { selector: 'strong' })).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: '文件功能菜单' }))
    const menu = await screen.findByRole('menu')
    const deleteItem = within(menu).getByRole('menuitem', {
      name: /删除数据集/,
    })
    expect(deleteItem).not.toHaveAttribute('aria-disabled', 'true')
    await user.click(deleteItem)

    const dialog = await screen.findByRole('dialog')
    expect(within(dialog).getByText('删除数据集')).toBeInTheDocument()
    expect(within(dialog).getByText(/将同时删除/)).toBeInTheDocument()
    expect(within(dialog).getByText(dataset.filename)).toBeInTheDocument()
    expect(mocks.deleteDataset).not.toHaveBeenCalled()

    await user.click(
      within(dialog).getByRole('button', { name: '确认删除' }),
    )

    await waitFor(() => {
      expect(mocks.deleteDataset).toHaveBeenCalledWith(
        DATASET_ID,
        expect.any(AbortSignal),
      )
    })
    await waitFor(() => expect(mocks.getDatasetList).toHaveBeenCalledTimes(2))
    expect(await screen.findByText('加载 NetCDF 数据集')).toBeInTheDocument()
    expect(
      screen.queryByRole('button', { name: /sample_climate\.nc/ }),
    ).not.toBeInTheDocument()
    expect(mocks.getDatasetMetadata).toHaveBeenCalledTimes(1)
  })

  it('keeps the selected dataset and shows an error when deletion fails', async () => {
    const user = userEvent.setup()
    const dataset = {
      dataset_id: DATASET_ID,
      filename: 'sample_climate.nc',
    }
    mocks.getDatasetList.mockReset().mockResolvedValue([dataset])
    mocks.getDatasetMetadata.mockResolvedValue(METADATA)
    mocks.deleteDataset.mockRejectedValue(
      new ApiError('删除数据集失败。', {
        status: 500,
        code: 'DELETE_FAILED',
      }),
    )
    await renderAt('/workspace')

    await user.click(
      await screen.findByRole('button', { name: /sample_climate\.nc/ }),
    )
    expect(await screen.findByText('temperature', { selector: 'strong' })).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: '文件功能菜单' }))
    const menu = await screen.findByRole('menu')
    await user.click(
      within(menu).getByRole('menuitem', { name: /删除数据集/ }),
    )
    const dialog = await screen.findByRole('dialog')
    await user.click(
      within(dialog).getByRole('button', { name: '确认删除' }),
    )

    expect(await screen.findByText('删除数据集失败。')).toBeInTheDocument()
    expect(await screen.findByText('temperature', { selector: 'strong' })).toBeInTheDocument()
    expect(
      screen.getByRole('button', { name: /sample_climate\.nc/ }),
    ).toHaveAttribute('aria-pressed', 'true')
    expect(mocks.getDatasetList).toHaveBeenCalledTimes(1)
  })

  it('uploads a real file through the existing endpoint and renders returned metadata', async () => {
    const user = userEvent.setup()
    const file = netcdfFile()
    const blob = new Blob(['downloaded bytes'], {
      type: 'application/x-netcdf',
    })
    mocks.uploadDataset.mockResolvedValue({
      dataset_id: DATASET_ID,
      filename: file.name,
    })
    mocks.getDatasetList
      .mockReset()
      .mockResolvedValueOnce([])
      .mockResolvedValueOnce([
        { dataset_id: DATASET_ID, filename: file.name },
      ])
    mocks.getDatasetMetadata.mockResolvedValue(METADATA)
    mocks.downloadDatasetFile.mockResolvedValue(blob)
    const createObjectURL = vi
      .spyOn(URL, 'createObjectURL')
      .mockReturnValue('blob:download')
    vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => undefined)
    const anchorClick = vi
      .spyOn(HTMLAnchorElement.prototype, 'click')
      .mockImplementation(() => undefined)
    const { container } = await renderAt('/workspace')
    await screen.findByText('API 在线')

    chooseFile(container, file)

    expect(await screen.findByText('temperature', { selector: 'strong' })).toBeInTheDocument()
    expect(screen.getByText('float32')).toBeInTheDocument()
    expect(await screen.findByText('结构已读取')).toBeInTheDocument()
    expect(mocks.getDatasetList).toHaveBeenCalledTimes(2)
    expect(
      screen.getByRole('button', { name: /sample_climate\.nc/ }),
    ).toHaveAttribute('aria-pressed', 'true')
    expect(mocks.uploadDataset).toHaveBeenCalledTimes(1)
    expect(mocks.uploadDataset.mock.calls[0]?.[0]).toBe(file)
    expect(mocks.getDatasetMetadata).toHaveBeenCalledWith(
      DATASET_ID,
      expect.any(AbortSignal),
    )

    await user.click(screen.getByRole('button', { name: '文件功能菜单' }))
    const menu = await screen.findByRole('menu')
    await user.click(
      within(menu).getByRole('menuitem', { name: /下载原文件/ }),
    )

    await waitFor(() => {
      expect(mocks.downloadDatasetFile).toHaveBeenCalledWith(
        DATASET_ID,
        expect.any(AbortSignal),
      )
    })
    expect(createObjectURL).toHaveBeenCalledWith(blob)
    expect(anchorClick).toHaveBeenCalledTimes(1)
  })

  it('ignores stale metadata when a second upload replaces the first', async () => {
    let finishFirst!: (data: DatasetMetadata) => void
    mocks.uploadDataset
      .mockResolvedValueOnce({ dataset_id: 'a'.repeat(32), filename: 'old.nc' })
      .mockResolvedValueOnce({ dataset_id: DATASET_ID, filename: METADATA.filename })
    mocks.getDatasetMetadata
      .mockReturnValueOnce(new Promise<DatasetMetadata>((resolve) => { finishFirst = resolve }))
      .mockResolvedValueOnce(METADATA)
    const { container } = await renderAt()
    chooseFile(container, netcdfFile('old.nc'))
    await screen.findByText('正在读取数据集结构')
    const signal = mocks.getDatasetMetadata.mock.calls[0][1] as AbortSignal
    chooseFile(container, netcdfFile())
    await screen.findByText('temperature', { selector: 'strong' })
    expect(signal.aborted).toBe(true)
    await act(async () => finishFirst({ ...METADATA, filename: 'old.nc', variables: [] }))
    expect(screen.getByText('temperature', { selector: 'strong' })).toBeInTheDocument()
    expect(screen.queryByText('old.nc')).not.toBeInTheDocument()
  })

  it('shows a backend error, keeps the dataset, and retries metadata loading', async () => {
    const file = netcdfFile()
    mocks.uploadDataset.mockResolvedValue({
      dataset_id: DATASET_ID,
      filename: file.name,
    })
    mocks.getDatasetMetadata
      .mockRejectedValueOnce(
        new ApiError('上传文件不是可读取的 NetCDF 文件。', {
          status: 422,
          code: 'INVALID_NETCDF_FILE',
        }),
      )
      .mockResolvedValueOnce(METADATA)
    const { container } = await renderAt('/workspace')
    await screen.findByText('API 在线')

    chooseFile(container, file)

    expect(
      await screen.findByText('上传文件不是可读取的 NetCDF 文件。'),
    ).toBeInTheDocument()
    expect(screen.getByText('INVALID_NETCDF_FILE')).toBeInTheDocument()
    expect(screen.getByText('尚未读取到数据集结构')).toBeInTheDocument()

    await userEvent
      .setup()
      .click(screen.getByRole('button', { name: '重试读取结构' }))

    expect(await screen.findByText('temperature', { selector: 'strong' })).toBeInTheDocument()
    expect(mocks.getDatasetMetadata).toHaveBeenCalledTimes(2)
    expect(
      screen.queryByText('上传文件不是可读取的 NetCDF 文件。'),
    ).not.toBeInTheDocument()
  })

  it('rejects an unsupported file locally before calling upload', async () => {
    const { container } = await renderAt('/workspace')
    await screen.findByText('API 在线')

    chooseFile(
      container,
      new File(['plain text'], 'notes.txt', { type: 'text/plain' }),
    )

    expect(
      await screen.findByText('仅支持 .nc、.nc4 或 .cdf 格式的 NetCDF 文件。'),
    ).toBeInTheDocument()
    expect(screen.getByText('UNSUPPORTED_FILE_TYPE')).toBeInTheDocument()
    expect(mocks.uploadDataset).not.toHaveBeenCalled()
  })

  it('navigates between workspace and chat while keeping the global shell', async () => {
    const user = userEvent.setup()
    const { router } = await renderAt('/workspace?view=chart')
    await screen.findByText('API 在线')

    await user.click(screen.getByRole('link', { name: 'Climate Agent' }))

    expect(
      await screen.findByRole('heading', { name: 'Climate Agent', level: 1 }),
    ).toBeInTheDocument()
    expect(router.state.location.pathname).toBe('/chat')
    const toolbar = screen.getByRole('navigation', { name: '功能工具栏' })
    expect(within(toolbar.closest('header')!).queryByText('对话', { exact: true })).not.toBeInTheDocument()
    const sessionsHeading = screen.getByRole('heading', { name: '会话', level: 2 })
    expect(sessionsHeading.parentElement).toContainElement(screen.getByRole('button', { name: '折叠侧边栏' }))
    expect(
      screen.getByRole('heading', { name: '当前数据上下文', level: 2 }),
    ).toBeInTheDocument()
    expect(
      screen.getByRole('log', { name: '聊天消息' }),
    ).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: '开始对话' })).toBeInTheDocument()
    expect(
      screen.getByRole('textbox', { name: '消息输入' }),
    ).toBeEnabled()
    expect(screen.getByRole('button', { name: '发送' })).toBeDisabled()
    expect(screen.getByRole('button', { name: '选择数据集' })).toBeEnabled()
    const example = '如何用 NetCDF 数据开始分析？'
    await user.click(screen.getByRole('button', { name: example }))
    expect(screen.getByRole('button', { name: example, pressed: true })).toBeVisible()
    expect(screen.getByRole('textbox', { name: '消息输入' })).toHaveValue(example)
    expect(agentSocket.chat).not.toHaveBeenCalled()
    expect(screen.queryByRole('button', { name: /返回工作[台区]/ })).not.toBeInTheDocument()
    const workspace = screen.getByRole('link', { name: '数据工作台' })
    expect(workspace).toHaveAttribute('href', '/workspace?view=chart')
    await user.click(workspace)

    expect(
      await screen.findByRole('heading', { name: '图表视图', level: 1 }),
    ).toBeInTheDocument()
    expect(router.state.location.pathname).toBe('/workspace')
  })

  it('adds catalog datasets to Agent without navigating and preserves independent settings', async () => {
    const user = userEvent.setup()
    const other = { dataset_id: 'a1'.repeat(16), filename: 'precipitation.nc' }
    mocks.getDatasetList.mockResolvedValue([{ dataset_id: DATASET_ID, filename: METADATA.filename }, other])
    mocks.getDatasetMetadata.mockImplementation(async (id: string) => id === DATASET_ID ? METADATA : {
      ...METADATA, filename: other.filename, variables: [{ ...METADATA.variables[0], name: 'precipitation' }],
    })
    agentSocket.chat.mockResolvedValue({ status: 'completed', answer: '已读取数据。', tool_calls: [], results: [] })
    const { router } = await renderAt('/chat')
    const sidebar = within(screen.getByRole('complementary', { name: '对话侧栏' }))

    await user.click(screen.getByRole('button', { name: '数据功能菜单' }))
    await user.click(await screen.findByRole('menuitem', { name: /数据集目录/ }))
    const catalog = await screen.findByRole('dialog', { name: '添加数据集到 Agent' })
    await user.click(await within(catalog).findByRole('button', { name: /sample_climate\.nc/ }))
    expect(router.state.location.pathname).toBe('/chat')

    const first = (await sidebar.findByText(METADATA.filename)).closest('details')!
    expect(within(first).getByRole('combobox', { name: '变量选择' })).toBeEnabled()
    const firstTime = within(first).getByLabelText('时间范围起始')
    await waitFor(() => expect(firstTime).toBeEnabled())
    await user.type(firstTime, '1900')
    await user.type(within(first).getByLabelText('时间范围结束'), '2000')

    const contextToggle = sidebar.getByRole('button', { name: '当前数据上下文' })
    expect(contextToggle).toHaveAttribute('aria-expanded', 'true')
    await user.click(contextToggle)
    expect(contextToggle).toHaveAttribute('aria-expanded', 'false')
    expect(firstTime).not.toBeVisible()
    expect(sidebar.getByRole('button', { name: '新对话' })).toBeVisible()
    await user.keyboard('{Enter}')
    expect(contextToggle).toHaveAttribute('aria-expanded', 'true')
    expect(firstTime).toBeVisible()
    expect(firstTime).toHaveValue('1900')

    await user.click(first.querySelector('summary')!)
    expect(firstTime).not.toBeVisible()
    await user.click(sidebar.getByRole('button', { name: '添加数据集' }))
    const nextCatalog = await screen.findByRole('dialog', { name: '添加数据集到 Agent' })
    await user.click(await within(nextCatalog).findByRole('button', { name: /precipitation\.nc/ }))
    const second = (await sidebar.findByText(other.filename)).closest('details')!
    await waitFor(() => expect(within(second).getByLabelText('时间范围起始')).toBeEnabled())
    expect(within(second).getByLabelText('时间范围起始')).toHaveValue('')
    expect(within(second).getByText('当前')).toBeVisible()

    await user.click(first.querySelector('summary')!)
    expect(firstTime).toHaveValue('1900')
    await user.click(within(first).getByRole('button', { name: '设为当前' }))
    await user.type(screen.getByRole('textbox', { name: '消息输入' }), '读取所选变量')
    await user.click(screen.getByRole('button', { name: '发送' }))
    expect(await screen.findByText('已读取数据。')).toBeVisible()
    expect(agentSocket.chat).toHaveBeenCalledWith(expect.objectContaining({
      context: {
        dataset_id: DATASET_ID,
        selection: { variable: 'temperature', dimensions: { time: 'time', lat: 'lat', lon: null }, time_range: [1900, 2000] },
        reference_datasets: [{
          dataset_id: other.dataset_id,
          selection: { variable: 'precipitation', dimensions: { time: 'time', lat: 'lat', lon: null } },
        }],
      },
    }), expect.any(AbortSignal), expect.any(Function))

    await user.click(screen.getByRole('link', { name: '数据工作台' }))
    expect(screen.getByRole('combobox', { name: '变量选择' })).toBeDisabled()
  })

  it('renders Markdown in both sides of the conversation', async () => {
    const user = userEvent.setup()
    agentSocket.chat.mockResolvedValue({
      status: 'completed', tool_calls: [], results: [],
      answer: '## 分析结果\n\n| 变量 | 单位 |\n| --- | --- |\n| `temperature` | K |',
    })
    await renderAt('/chat')
    const draft = screen.getByRole('textbox', { name: '消息输入' })
    await user.type(draft, '**选取变量**')
    await user.keyboard('{Shift>}{Enter}{Enter}{/Shift}')
    await user.type(draft, '- temperature')
    expect(draft).toHaveValue('**选取变量**\n\n- temperature')
    expect(agentSocket.chat).not.toHaveBeenCalled()
    await user.keyboard('{Enter}')
    const log = within(screen.getByRole('log', { name: '聊天消息' }))
    expect(log.getByText('选取变量', { selector: 'strong' })).toBeVisible()
    expect(log.getByText('temperature', { selector: 'li' })).toBeVisible()
    expect(await log.findByRole('heading', { name: '分析结果', level: 2 })).toBeVisible()
    expect(within(log.getByRole('table')).getByText('temperature', { selector: 'code' })).toBeVisible()
  })

  it('supports modifier send shortcuts and lets Enter confirm IME composition', async () => {
    const user = userEvent.setup()
    agentSocket.chat.mockResolvedValue({ status: 'completed', answer: '收到。', tool_calls: [], results: [] })
    await renderAt('/chat')
    await screen.findByRole('heading', { name: '开始对话' })
    const draft = screen.getByRole('textbox', { name: '消息输入' })
    await user.type(draft, '当前变量')

    fireEvent.compositionStart(draft)
    fireEvent.keyDown(draft, { key: 'Enter' })
    fireEvent.compositionEnd(draft)
    fireEvent.keyDown(draft, { key: 'Enter', keyCode: 229 })
    expect(agentSocket.chat).not.toHaveBeenCalled()
    expect(draft).toHaveValue('当前变量')

    await user.keyboard('{Control>}{Enter}{/Control}')
    await waitFor(() => expect(agentSocket.chat).toHaveBeenCalledTimes(1))
    expect(agentSocket.chat.mock.calls[0][0].message).toBe('当前变量')
    await screen.findByText('收到。')

    await user.type(draft, '继续分析')
    await user.keyboard('{Meta>}{Enter}{/Meta}')
    await waitFor(() => expect(agentSocket.chat).toHaveBeenCalledTimes(2))
    expect(agentSocket.chat.mock.calls[1][0].message).toBe('继续分析')
  })

  it('sends the current workspace selection and renders the tool record and period result', async () => {
    const user = userEvent.setup()
    const selection = {
      variable: 'temperature', dimensions: { time: 'time', lat: 'lat', lon: null },
      time_range: [2000, 2100] as [number, number],
    }
    const response: AgentChatResponse = {
      status: 'completed',
      answer: '识别到约 32 年的显著周期。',
      tool_calls: [{
        id: 'period-1', name: 'identify_period', arguments: { period_range: [20, 80], reduce_dims: ['lat'] },
        duration_ms: 42, error: null,
      }],
      results: [{
        tool: 'identify_period', tool_call_id: 'period-1', dataset_id: DATASET_ID, selection: { ...selection, reduce_dims: ['lat'] },
        data: {
          variable: 'temperature', time_unit: 'year', sampling_interval: 1, sample_count: 101,
          time_range: selection.time_range, cache_hit: false, cache_key: 'test-period',
          method: 'spectral_peak', period: 32, period_range: [20, 80], significance_level: 0.95,
          peaks: { spectral_peak: [{ period: 32, statistic: 8, p_value: 0.01 }] },
          significance: { model: 'ar1_monte_carlo', p_value: 0.01, level: 0.95, significant: true, simulations: 999, seed: 0, lag1: 0.1 },
        },
      }],
    }
    mocks.getDatasetList.mockResolvedValue([{ dataset_id: DATASET_ID, filename: METADATA.filename }])
    mocks.getDatasetMetadata.mockResolvedValue(METADATA)
    agentSocket.chat.mockResolvedValue(response)
    await renderAt('/workspace')
    await user.click(await screen.findByRole('button', { name: /sample_climate\.nc/ }))

    await screen.findByText('float32')
    const variableSelect = screen.getByRole('combobox', { name: '变量选择' })
    expect(variableSelect).toBeEnabled()
    const datasetToggle = screen.getByRole('button', { name: '当前数据集' })
    const timeStart = screen.getByLabelText('时间范围起始')
    const latMin = screen.getByLabelText('纬度范围最小值')
    const timeDimension = screen.getByRole('combobox', { name: 'time 角色维度' })
    await waitFor(() => expect(timeStart).toBeEnabled())
    await user.type(timeStart, '2000')
    await user.click(datasetToggle)
    expect(datasetToggle).toHaveAttribute('aria-expanded', 'false')
    expect(variableSelect).not.toBeVisible()
    expect(timeStart).not.toBeVisible()
    expect(latMin).not.toBeVisible()
    expect(timeDimension).not.toBeVisible()
    expect(screen.getByRole('list', { name: '已上传数据集' })).toBeVisible()
    await user.keyboard('{Enter}')
    expect(datasetToggle).toHaveAttribute('aria-expanded', 'true')
    expect(variableSelect).toBeVisible()
    expect(timeStart).toBeVisible()
    expect(timeStart).toHaveValue('2000')
    expect(latMin).toBeVisible()
    expect(timeDimension).toBeVisible()
    await user.type(screen.getByLabelText('时间范围结束'), '2100')
    await user.click(screen.getByRole('link', { name: 'Climate Agent' }))
    expect(screen.queryByRole('checkbox', { name: /对 lat 等权平均/ })).not.toBeInTheDocument()
    const message = '先沿纬度等权平均，再识别 20 到 80 年之间的显著周期'
    await user.type(screen.getByRole('textbox', { name: '消息输入' }), message)
    await user.click(screen.getByRole('button', { name: '发送' }))

    await waitFor(() => expect(agentSocket.chat).toHaveBeenCalledExactlyOnceWith({
      message,
      context: { dataset_id: DATASET_ID, selection },
      conversation_id: expect.stringMatching(/^[a-f0-9-]{36}$/),
      create_conversation: true,
    }, expect.any(AbortSignal), expect.any(Function)))
    expect(await screen.findByText(response.answer)).toBeVisible()
    const tools = screen.getByRole('region', { name: '执行过程' })
    expect(within(tools).getByText('完成 · 42 ms')).toBeVisible()
    await user.click(within(tools).getByText('周期识别'))
    expect(within(tools).getByText('period-1')).toBeVisible()
    expect(within(tools).getByText('对 lat 等权平均')).toBeVisible()
    const result = screen.getByRole('table', { name: '功率谱峰值' })
    expect(within(result).getByText('32')).toBeVisible()
    expect(within(result).getByText('0.01')).toBeVisible()
    expect(screen.queryByRole('table', { name: '自相关峰值' })).not.toBeInTheDocument()

    await user.click(screen.getByRole('link', { name: '数据工作台' }))
    expect(await screen.findByLabelText('时间范围起始')).toHaveValue('2000')
    await user.click(screen.getByRole('link', { name: 'Climate Agent' }))
    expect(await screen.findByText(response.answer)).toBeVisible()
  })

  it('shows chat API errors and keeps a late answer out of a new conversation', async () => {
    const user = userEvent.setup()
    let finish!: (response: AgentChatResponse) => void
    agentSocket.chat
      .mockRejectedValueOnce(new ApiError('Agent 尚未配置模型。', { status: 503, code: 'AGENT_NOT_CONFIGURED' }))
      .mockReturnValueOnce(new Promise<AgentChatResponse>((resolve) => { finish = resolve }))
    mocks.getAgentConversations.mockResolvedValue([OTHER_CONVERSATION, CONVERSATION])
    sessionStorage.setItem('agent-active-conversation', CONVERSATION.id)
    await renderAt('/chat')
    const input = screen.getByRole('textbox', { name: '消息输入' })

    await waitFor(() => expect(mocks.getAgentConversationHistory).toHaveBeenCalled())
    await user.type(input, '检查当前数据集')
    await user.click(screen.getByRole('button', { name: '发送' }))
    expect(await screen.findByText('Agent 尚未配置模型。')).toBeVisible()
    expect(screen.getByText('AGENT_NOT_CONFIGURED')).toBeVisible()

    await user.type(input, '第二条消息')
    await user.click(screen.getByRole('button', { name: '发送' }))
    expect(await screen.findByText('正在等待 Agent 回复…')).toBeVisible()
    expect(screen.getByRole('button', { name: '发送' })).toBeDisabled()
    await user.click(screen.getByRole('button', { name: '新对话' }))
    expect(screen.getByRole('button', { name: CONVERSATION.title })).not.toHaveAttribute('aria-current')
    await act(async () => finish({ status: 'completed', answer: '过期的答复', tool_calls: [], results: [] }))
    expect(screen.queryByText('过期的答复')).not.toBeInTheDocument()
    expect(screen.getByRole('heading', { name: '开始对话' })).toBeVisible()
  })

  it('keeps streamed replies and tools in order and restores collapsed history after remounting', async () => {
    const user = userEvent.setup()
    let finish!: (response: AgentChatResponse) => void
    let receive!: (event: AgentStreamProgress) => void
    agentSocket.chat.mockImplementation((_request, _signal, onProgress) => new Promise((resolve) => {
      receive = onProgress
      finish = resolve
    }))
    const call = { id: 'line-live', name: 'plot_time_series', arguments: {}, duration_ms: 12, error: null }
    const inspection = {
      id: 'inspect-live', name: 'inspect_dataset', arguments: {}, duration_ms: 0,
      error: { code: 'INVALID_TOOL_ARGUMENTS', message: '参数无效。', details: {} },
    }
    const result = {
      tool: 'plot_time_series' as const, tool_call_id: call.id, dataset_id: DATASET_ID,
      selection: { variable: 'signal', dimensions: { time: 'year' } },
      data: {
        variable: 'signal', dimensions: { time: 'year' }, dims: ['year'], shape: [2],
        coordinates: { year: [2000, 2001] }, values: [1, 2], long_name: null, units: 'K', cache_hit: false,
      },
    }
    mocks.getAgentConversations.mockResolvedValue([CONVERSATION, OTHER_CONVERSATION])
    const { unmount } = await renderAt('/chat')
    await user.type(screen.getByRole('textbox', { name: '消息输入' }), '绘制时间序列')
    await user.click(screen.getByRole('button', { name: '发送' }))

    act(() => {
      receive({ type: 'model_started' })
      receive({ type: 'reasoning_delta', text: '核对时间维度。' })
      receive({ type: 'answer_delta', text: '先读取时间坐标。' })
      receive({ type: 'tool_started', call })
    })
    expect(screen.getByText('思考摘要')).toBeVisible()
    expect(screen.getByText('核对时间维度。')).toBeVisible()
    const tools = within(screen.getByRole('region', { name: '执行过程' }))
    expect(tools.getByText('运行中…')).toBeVisible()
    const timelineLabels = () => Array.from(screen.getByRole('region', { name: '执行过程' }).querySelectorAll('ol > li > details > summary'),
      (item) => item.firstChild?.textContent)
    expect(timelineLabels()).toEqual(['中间回复', '绘制时间序列'])

    act(() => receive({ type: 'tool_finished', call, result, checkpoint: null }))
    expect(await tools.findByRole('img', { name: '变量序列 ECharts 图' })).toBeVisible()
    expect(tools.getByText('完成 · 12 ms')).toBeVisible()
    act(() => {
      receive({ type: 'model_started' })
      receive({ type: 'answer_delta', text: '再核对数据集。' })
      receive({ type: 'tool_finished', call: inspection, result: null, checkpoint: null })
      receive({ type: 'model_started' })
      receive({ type: 'answer_delta', text: '**已绘制**' })
    })
    const expectedOrder = ['中间回复', '绘制时间序列', '中间回复', '数据集检查']
    expect(timelineLabels()).toEqual(expectedOrder)
    expect(screen.getByText('先读取时间坐标。')).toBeVisible()
    expect(screen.getByText('再核对数据集。')).toBeVisible()
    expect(screen.getByText('已绘制', { selector: 'strong' })).toBeVisible()
    expect(screen.getByRole('button', { name: '发送' })).toBeDisabled()

    const response: AgentChatResponse = {
      turn_id: 42, status: 'completed', answer: '**已绘制**时间序列。',
      reasoning_summary: '核对时间维度。', tool_calls: [call, inspection], results: [result],
      timeline: [
        { type: 'reply', text: '先读取时间坐标。' }, { type: 'tool', id: call.id },
        { type: 'reply', text: '再核对数据集。' }, { type: 'tool', id: inspection.id },
      ],
    }
    await act(async () => finish(response))
    expect(screen.getByText('已绘制', { selector: 'strong' })).toBeVisible()
    expect(screen.queryByText('Agent 正在处理…')).not.toBeInTheDocument()
    expect(timelineLabels()).toEqual(expectedOrder)
    const timeline = within(screen.getByRole('region', { name: '执行过程' }))
    const timelineHeading = timeline.getByText('执行过程')
    expect(timelineHeading.closest('details')).toHaveAttribute('open')
    const chartCard = timeline.getByText('完成 · 12 ms').closest('details')!
    const reasoningCard = screen.getByText('思考摘要')
    const intermediateCards = screen.getAllByText('中间回复')
    for (const card of [chartCard, reasoningCard.closest('details'), ...intermediateCards.map((item) => item.closest('details'))]) {
      expect(card).not.toHaveAttribute('open')
    }
    expect(screen.getByText('核对时间维度。')).not.toBeVisible()
    expect(screen.getByText('先读取时间坐标。')).not.toBeVisible()
    await user.click(reasoningCard)
    for (const card of intermediateCards) await user.click(card)
    await user.click(chartCard.querySelector('summary')!)
    expect(screen.getByText('核对时间维度。')).toBeVisible()
    expect(screen.getByText('先读取时间坐标。')).toBeVisible()
    expect(screen.getByText('再核对数据集。')).toBeVisible()
    expect(within(chartCard).getByRole('img', { name: '变量序列 ECharts 图' })).toBeVisible()

    await user.click(timelineHeading)
    expect(timelineHeading.closest('details')).not.toHaveAttribute('open')
    expect(screen.getByText('先读取时间坐标。')).not.toBeVisible()
    expect(screen.getByText('已绘制', { selector: 'strong' })).toBeVisible()
    await user.click(timelineHeading)
    expect(screen.getByText('先读取时间坐标。')).toBeVisible()
    expect(within(chartCard).getByRole('img', { name: '变量序列 ECharts 图' })).toBeVisible()

    mocks.getAgentConversationHistory.mockImplementation(async (id: string) => ({
      turns: id === CONVERSATION.id ? [{
        id: 42, message: '绘制时间序列', filename: null, context: { dataset_id: null, selection: null }, response, error: null,
      }] : [],
      next_before: null,
    }))
    unmount()
    await renderAt('/chat')
    const [restored] = await screen.findAllByText('中间回复')
    expect(timelineLabels()).toEqual(expectedOrder)
    expect(screen.getByText('执行过程').closest('details')).toHaveAttribute('open')
    expect(restored.closest('details')).not.toHaveAttribute('open')
    await user.click(restored)
    expect(screen.getByText('先读取时间坐标。')).toBeVisible()
  })

  it('renders analysis and preprocessing results saved in chat history', async () => {
    const user = userEvent.setup()
    const dimensions = { time: 'year' }
    const selection = { variable: 'signal', dimensions }
    const time = [2000, 2001, 2002]
    const resultId = 'a3'.repeat(16)
    const base = {
      variable: 'signal', time_unit: 'year', sample_count: 3, sampling_interval: 1,
      cache_hit: false, cache_key: 'test',
    }
    const response: AgentChatResponse = {
      status: 'completed',
      answer: '已完成工作台分析。',
      tool_calls: [
        { id: 'summary', name: 'summarize_series', arguments: {}, duration_ms: 10, error: null },
        { id: 'eof', name: 'spatial_analysis', arguments: { method: 'eof' }, duration_ms: 11, error: null },
        { id: 'power', name: 'power_spectrum', arguments: {}, duration_ms: 12, error: null },
        { id: 'wavelet', name: 'wavelet_analysis', arguments: {}, duration_ms: 13, error: null },
        { id: 'eemd', name: 'emd_decomposition', arguments: { method: 'eemd' }, duration_ms: 14, error: null },
        { id: 'preview', name: 'preview_preprocessing', arguments: {}, duration_ms: 14, error: null },
      ],
      results: [
        {
          tool: 'summarize_series', tool_call_id: 'summary', dataset_id: DATASET_ID, selection,
          data: {
            ...base, unit: 'K', total_count: 3, valid_count: 2, missing_count: 1,
            mean: 2, std: 1.414214, variance: 2, minimum: 1, maximum: 3, range: 2, skewness: null, kurtosis: null,
            quantiles: { '0.5': 2 }, histogram: { edges: [1, 2, 3], counts: [1, 1] },
          },
        },
        {
          tool: 'spatial_analysis', tool_call_id: 'eof', dataset_id: DATASET_ID, selection,
          reference: null, reference_filename: null,
          data: {
            ...base, method: 'eof', reference_variable: null, lat: [10, 20], lon: [100, 110],
            time, coefficient_units: 'K', significance_level: 0.05, pattern_correlation: null, paired_cells: null,
            layers: [{
              key: 'eof-1', label: 'EOF 1', units: null, values: [[1, 2], [3, 4]], significant: null,
              explained_variance: 3, explained_variance_ratio: 0.75, coefficients: [-1, 0, 1],
            }],
          },
        },
        {
          tool: 'power_spectrum', tool_call_id: 'power', dataset_id: DATASET_ID, selection, period_range: null,
          data: {
            ...base, method: 'periodogram', dims: ['freq'], coordinates: { freq: [0.1, 0.2, 0.3] },
            freq: [0.1, 0.2, 0.3], power: [1, 4, 2], thresholds: { '90': [1, 2, 1], '95': [1, 3, 1], '99': [1, 5, 1] },
            mctest: false, hifac: 1, significance: null, significance_level: null,
          },
        },
        {
          tool: 'wavelet_analysis', tool_call_id: 'wavelet', dataset_id: DATASET_ID,
          selection: { ...selection, reduce_dims: ['lat'] }, period_range: [2, 8], input_result_id: resultId,
          data: {
            ...base, time, period: [2, 4, 8], power: [[1, 1, 2], [1, 6, 1], [1, 1, 1]],
            significance: [[0, 0, 1], [0, 2, 0], [0, 0, 0]], coi: [0, 5, 0], mother: 'morlet',
            significance_level: 0.95, lag1: 0.1, global_ws: [1, 4, 1], global_signif: [2, 3, 2],
          },
        },
        {
          tool: 'emd_decomposition', tool_call_id: 'eemd', dataset_id: DATASET_ID, selection,
          data: {
            ...base, method: 'eemd', time, unit: 'K', input: [8, 10, 11],
            components: { eimf0: [-1, 1, 0], trend: [9, 9, 11] }, noise_width: 0.12,
            variance_contributions: {
              eimf0: { original_ratio: 0.5, normalized_ratio: 0.4 },
              trend: { original_ratio: 0.75, normalized_ratio: 0.6 },
            },
          },
        },
        {
          tool: 'preview_preprocessing', tool_call_id: 'preview', dataset_id: DATASET_ID, selection, result_id: resultId,
          data: {
            variable: 'signal', dimensions, dims: ['year'], coordinates: { year: time },
            shape: [3], values: [null, 1, null], units: 'K', long_name: null, cache_hit: false, cache_key: 'preview',
            operations: [{ op: 'detrend', params: { dim: 'year' } }, { op: 'smooth', params: { dim: 'year', window: 3 } }],
          },
        },
      ],
    }
    mocks.getAgentConversations.mockResolvedValue([CONVERSATION])
    mocks.getAgentConversationHistory.mockResolvedValue({
      turns: [{
        id: 1, message: '计算功率谱和小波谱，预览去趋势和平滑', filename: 'signal.nc',
        context: { dataset_id: DATASET_ID, selection }, response, error: null,
      }],
      next_before: null,
    })
    await renderAt('/chat')

    const calls = await screen.findByRole('region', { name: '执行过程' })
    expect(within(calls).getAllByText(/使用预处理结果/)).toHaveLength(1)
    await user.click(within(calls).getByText('描述统计'))
    expect(await screen.findByRole('img', { name: '样本分布直方图' })).toBeVisible()
    expect(screen.getByRole('row', { name: '缺测样本数 1' })).toBeVisible()
    await user.click(within(calls).getByText('空间分析'))
    const modes = within(await screen.findByRole('region', { name: 'EOF 空间模态' }))
    expect(modes.getByRole('img', { name: 'EOF 1等值图' })).toBeVisible()
    expect(modes.getByRole('img', { name: 'EOF 1 时间系数' })).toBeVisible()
    expect(modes.getByText('解释方差 3（75%）')).toBeVisible()
    const filenames: string[] = []
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) {
      filenames.push(this.download)
    })
    const blobs = vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:chart')
    await user.click(modes.getByRole('button', { name: '导出 EOF 1等值图' }))
    await user.click(await screen.findByRole('menuitem', { name: '导出为 NetCDF' }))
    expect(filenames).toEqual(['signal-EOF 1.nc'])
    const netcdf = blobs.mock.lastCall?.[0]
    if (!(netcdf instanceof Blob)) throw new Error('Missing chart export')
    expect(Array.from(new Uint8Array(await netcdf.slice(0, 4).arrayBuffer()))).toEqual([67, 68, 70, 1])
    expect(screen.queryByRole('img', { name: '功率谱图' })).not.toBeInTheDocument()
    const spectrum = within(calls).getByText('计算功率谱')
    await user.click(spectrum)
    expect(await within(spectrum.closest('details')!).findByRole('img', { name: '功率谱图' })).toBeVisible()
    const wavelet = within(calls).getByText('小波分析')
    await user.click(wavelet)
    const details = within(wavelet.closest('details')!)
    expect(await details.findByRole('img', { name: '小波功率热力图与影响锥' })).toBeVisible()
    expect(details.getByRole('img', { name: '全局小波谱图' })).toBeVisible()
    expect(details.getByText(resultId)).toBeVisible()
    expect(details.getByText(/对 lat 等权平均/)).toBeVisible()
    await user.click(wavelet)
    expect(details.getByRole('img', { name: '全局小波谱图', hidden: true })).not.toBeVisible()
    const emd = within(calls).getByText('EMD/EEMD 分解')
    await user.click(emd)
    const emdResult = within(emd.closest('details')!)
    expect(emdResult.getByRole('img', { name: '方差贡献柱状图' })).toBeVisible()
    expect(emdResult.getByRole('img', { name: '独立趋势' })).toBeVisible()
    expect(emdResult.getByText('原始方差占比 50%')).toBeVisible()
    expect(emdResult.getByText('归一化方差占比 40%')).toBeVisible()
    expect(emdResult.getByRole('button', { name: '一键导出 EEMD 分解结果' })).toBeVisible()
    const previewCall = within(calls).getByText('预处理预览')
    await user.click(previewCall)
    const preview = await within(previewCall.closest('details')!).findByRole('region', { name: '预处理结果' })
    expect(within(preview).getByText('去趋势 → 滑动平均')).toBeVisible()
    expect(within(preview).getByRole('img', { name: '变量序列 ECharts 图' })).toBeVisible()
    expect(mocks.getVariableData).not.toHaveBeenCalled()
  })

  it('renders both charts from a saved turn independently of the current dataset', async () => {
    const user = userEvent.setup()
    const dimensions = { time: 'year', lat: 'latitude', lon: 'longitude' }
    const data = { variable: 'temperature', dimensions, long_name: '地表温度', units: 'K', cache_hit: false }
    const response: AgentChatResponse = {
      status: 'completed',
      answer: '已绘制两张图。',
      tool_calls: [
        { id: 'line', name: 'plot_time_series', arguments: {}, duration_ms: 12, error: null },
        { id: 'map', name: 'plot_spatial_field', arguments: {}, duration_ms: 13, error: null },
      ],
      results: [
        {
          tool: 'plot_time_series', tool_call_id: 'line', dataset_id: DATASET_ID,
          selection: { variable: 'temperature', dimensions, reduce_dims: ['latitude', 'longitude'] },
          data: { ...data, dims: ['year'], shape: [2], coordinates: { year: [2000, 2001] }, values: [280, 282] },
        },
        {
          tool: 'plot_spatial_field', tool_call_id: 'map', dataset_id: DATASET_ID,
          selection: { variable: 'temperature', dimensions, reduce_dims: ['year'] },
          data: {
            ...data, dims: ['longitude', 'latitude'], shape: [2, 2],
            coordinates: { longitude: [100, 120], latitude: [20, 10] },
            values: [[279, 280], [282, 283]],
          },
        },
      ],
    }
    mocks.getAgentConversations.mockResolvedValue([CONVERSATION])
    mocks.getAgentConversationHistory.mockResolvedValue({
      turns: [{
        id: 1, message: '绘制时序图和空间场', filename: 'sample_climate.nc',
        context: { dataset_id: DATASET_ID, selection: null }, response, error: null,
      }],
      next_before: null,
    })
    await renderAt('/chat')

    const lineCall = await screen.findByText('绘制时间序列')
    await user.click(lineCall)
    const line = await within(lineCall.closest('details')!).findByRole('region', { name: '时间序列' })
    expect(within(line).getByRole('img', { name: '变量序列 ECharts 图' })).toBeVisible()
    expect(within(line).getByText(/对 latitude、longitude 求平均/)).toBeVisible()
    const mapCall = screen.getByText('绘制空间场')
    await user.click(mapCall)
    const map = await within(mapCall.closest('details')!).findByRole('region', { name: '空间场' })
    expect(within(map).getByRole('img', { name: '二维空间场等值图' })).toBeVisible()
    expect(within(map).getByText(/对 year 求平均/)).toBeVisible()
    expect(mocks.getVariableData).not.toHaveBeenCalled()
  })

  it('reloads shared role mappings on returning from the Agent', async () => {
    const user = userEvent.setup()
    let saved: SavedDimensionMapping = { dimensions: { time: 'lat', lat: null, lon: null } }
    const buildPlot = (): AgentChatResponse => ({
      status: 'completed', answer: '已绘制时间序列。', turn_id: 42,
      tool_calls: [{ id: 'line', name: 'plot_time_series', arguments: {}, duration_ms: 12, error: null }],
      results: [{
        tool: 'plot_time_series', tool_call_id: 'line', dataset_id: DATASET_ID,
        selection: { variable: 'temperature', dimensions: saved.dimensions ?? {} },
        dimension_options: { time: ['time', 'lat'] },
        required_roles: ['time'],
        data: {
          variable: 'temperature', dimensions: saved.dimensions ?? {}, dims: [saved.dimensions?.time ?? 'time'],
          coordinates: { time: [2000, 2001], lat: [10, 20] }, values: [1, 2], shape: [2],
          units: 'K', long_name: null, cache_hit: false,
        },
      }],
    })
    mocks.getDatasetList.mockResolvedValue([{ dataset_id: DATASET_ID, filename: METADATA.filename }])
    mocks.getDatasetMetadata.mockResolvedValue(METADATA)
    mocks.getDimensionMapping.mockImplementation(async () => saved)
    mocks.saveDimensionMapping.mockImplementation(async (_datasetId, _variable, dimensions) => {
      saved = { dimensions }
      return saved
    })
    agentSocket.chat.mockImplementation(async () => buildPlot())
    agentSocket.resumePlot.mockImplementation(async (_conversationId, _turnId, body) => {
      saved = { dimensions: { ...saved.dimensions, ...body.dimensions } }
      return buildPlot()
    })
    await renderAt()
    await user.click(await screen.findByRole('button', { name: /sample_climate\.nc/ }))
    const mapping = (await screen.findByRole('heading', { name: '维度角色映射' })).closest('section')!
    const time = within(mapping).getByRole('combobox', { name: 'time 角色维度' })
    await waitFor(() => expect(time.closest('.ant-select')).toHaveTextContent('lat'))
    await user.click(time)
    await user.click(await screen.findByText('time', { selector: '.ant-select-item-option-content' }))
    await user.click(within(mapping).getByRole('button', { name: '保存映射' }))
    await waitFor(() => expect(mocks.saveDimensionMapping).toHaveBeenCalledWith(
      DATASET_ID, 'temperature', { time: 'time', lat: null, lon: null },
    ))
    expect(await within(mapping).findByText('已保存')).toBeVisible()

    await user.click(screen.getByRole('link', { name: 'Climate Agent' }))
    await user.type(screen.getByRole('textbox', { name: '消息输入' }), '绘制时间序列')
    await user.click(screen.getByRole('button', { name: '发送' }))
    const tools = await screen.findByRole('region', { name: '执行过程' })
    await user.click(within(tools).getByText('绘制时间序列'))
    await screen.findByRole('img', { name: '变量序列 ECharts 图' })
    expect(agentSocket.chat).toHaveBeenCalledWith(expect.objectContaining({
      context: { dataset_id: DATASET_ID, selection: { variable: 'temperature', dimensions: saved.dimensions } },
    }), expect.any(AbortSignal), expect.any(Function))
    await user.click(screen.getByRole('button', { name: '修改维度映射' }))
    const editor = screen.getByRole('form', { name: '维度角色映射' })
    await user.click(within(editor).getByRole('combobox', { name: '时间 (time)' }))
    await user.click(await screen.findByText('lat', { selector: '.ant-select-item-option-content' }))
    await user.click(within(editor).getByRole('button', { name: '保存并绘图' }))
    await waitFor(() => expect(screen.getByText('完成 · 12 ms').closest('details')).not.toHaveAttribute('open'))
    await user.click(screen.getByRole('link', { name: '数据工作台' }))
    const updatedTime = await screen.findByRole('combobox', { name: 'time 角色维度' })
    await waitFor(() => expect(updatedTime.closest('.ant-select')).toHaveTextContent('lat'))
    expect(mocks.getDimensionMapping).toHaveBeenLastCalledWith(DATASET_ID, 'temperature', expect.any(AbortSignal))
  })

  it('resumes a saved plot and can edit its confirmed mapping', async () => {
    const user = userEvent.setup()
    const turnId = 42
    const call = { id: 'map', name: 'plot_spatial_field', arguments: {}, duration_ms: 12, error: null }
    const awaiting: AgentChatResponse = {
      status: 'awaiting_mapping', answer: '请确认维度角色映射。', tool_calls: [call], results: [],
      turn_id: turnId, plot_checkpoints: [{
        tool: 'plot_spatial_field', tool_call_id: call.id, dataset_id: DATASET_ID,
        selection: { variable: 'temperature', dimensions: { lat: 'latitude', lon: null } },
        dimension_options: { lat: ['latitude', 'column'], lon: ['latitude', 'column'] },
      }],
    }
    const dimensions = { lat: 'latitude', lon: 'column' }
    const completed: AgentChatResponse = {
      status: 'completed', answer: '已绘制空间场。', tool_calls: [call], turn_id: turnId,
      results: [{
        tool: 'plot_spatial_field', tool_call_id: call.id, dataset_id: DATASET_ID,
        selection: { variable: 'temperature', dimensions },
        dimension_options: { time: ['latitude', 'column'], lat: ['latitude', 'column'], lon: ['latitude', 'column'] },
        required_roles: ['lat', 'lon'],
        data: {
          variable: 'temperature', dimensions, long_name: null, units: 'K', cache_hit: false,
          dims: ['latitude', 'column'], shape: [2, 2],
          coordinates: { latitude: [10, 20], column: [100, 120] }, values: [[1, 2], [3, 4]],
        },
      }],
    }
    mocks.getAgentConversations.mockResolvedValue([CONVERSATION])
    mocks.getAgentConversationHistory.mockResolvedValue({
      turns: [{
        id: turnId, message: '绘制空间场', filename: 'sample_climate.nc',
        context: { dataset_id: DATASET_ID, selection: null }, response: awaiting, error: null,
      }],
      next_before: null,
    })
    agentSocket.resumePlot
      .mockRejectedValueOnce(new ApiError('绘图暂时失败。', { status: 500, code: 'DATASET_UNAVAILABLE' }))
      .mockResolvedValueOnce(completed)
    await renderAt('/chat')

    const awaitingCard = await screen.findByText('绘制空间场', { selector: 'summary span' })
    expect(awaitingCard.closest('details')).not.toHaveAttribute('open')
    await user.click(awaitingCard)
    const form = await screen.findByRole('form', { name: '维度角色映射' })
    expect(within(form).getByText('latitude')).toBeVisible()
    const continueButton = within(form).getByRole('button', { name: '继续绘图' })
    expect(continueButton).toBeDisabled()
    await user.click(within(form).getByRole('combobox', { name: '经度 (lon)' }))
    expect(await screen.findByRole('option', { name: 'latitude' })).toHaveAttribute('aria-disabled', 'true')
    await user.click(await screen.findByText('column', { selector: '.ant-select-item-option-content' }))
    await user.click(continueButton)
    expect(await within(form).findByText('绘图暂时失败。')).toBeVisible()
    await user.click(continueButton)

    const completedCard = await screen.findByText('完成 · 12 ms')
    expect(completedCard.closest('details')).not.toHaveAttribute('open')
    await user.click(completedCard)
    expect(await screen.findByRole('img', { name: '二维空间场等值图' })).toBeVisible()
    expect(screen.queryByRole('form', { name: '维度角色映射' })).not.toBeInTheDocument()
    expect(agentSocket.resumePlot).toHaveBeenCalledTimes(2)
    expect(agentSocket.resumePlot).toHaveBeenLastCalledWith(
      CONVERSATION.id, turnId, { tool_call_id: call.id, dimensions }, expect.any(AbortSignal), expect.any(Function),
    )
    agentSocket.resumePlot.mockResolvedValueOnce(completed)
    await user.click(screen.getByRole('button', { name: '修改维度映射' }))
    const editor = screen.getByRole('form', { name: '维度角色映射' })
    expect(within(editor).getByRole('combobox', { name: /时间.*可选/ })).toHaveAttribute('aria-required', 'false')
    const save = within(editor).getByRole('button', { name: '保存并绘图' })
    expect(save).toBeEnabled()
    await user.click(save)
    await waitFor(() => expect(screen.getByText('完成 · 12 ms').closest('details')).not.toHaveAttribute('open'))
    await user.click(screen.getByText('完成 · 12 ms'))
    expect(await screen.findByRole('img', { name: '二维空间场等值图' })).toBeVisible()
    expect(agentSocket.resumePlot).toHaveBeenLastCalledWith(
      CONVERSATION.id, turnId, { tool_call_id: call.id, dimensions: { ...dimensions, time: null }, replace: true },
      expect.any(AbortSignal), expect.any(Function),
    )
    expect(agentSocket.chat).not.toHaveBeenCalled()
  })

  it('loads the selected conversation, switches histories, and loads earlier turns', async () => {
    const user = userEvent.setup()
    const turn = (id: number, answer: string) => ({
      id, message: `问题 ${id}`, context: { dataset_id: null, selection: null }, filename: null,
      response: { status: 'completed', answer, tool_calls: [], results: [] }, error: null,
    })
    mocks.getAgentConversations.mockResolvedValue([OTHER_CONVERSATION, CONVERSATION])
    mocks.getAgentConversationHistory.mockImplementation(async (id: string, before?: number) => {
      if (id === OTHER_CONVERSATION.id) return { turns: [turn(3, '其他会话的回复')], next_before: null }
      if (before) return { turns: [turn(1, '更早的回复')], next_before: null }
      return { turns: [turn(2, '已保存的回复')], next_before: 2 }
    })
    sessionStorage.setItem('agent-active-conversation', CONVERSATION.id)
    await renderAt('/chat')
    expect(await screen.findByText('已保存的回复')).toBeVisible()
    expect(screen.getByRole('button', { name: '加载更早消息' })).toBeEnabled()
    const history = screen.getByRole('button', { name: '历史提问导航' })
    await user.click(history)
    await user.click(await screen.findByRole('menuitem', { name: '加载更早提问' }))
    expect(await screen.findByText('更早的回复')).toBeVisible()
    expect(screen.getByText('已保存的回复')).toBeVisible()
    await user.click(await screen.findByRole('menuitem', { name: '问题 1' }))
    expect(history).toHaveAttribute('aria-expanded', 'false')
    expect(screen.getByText('更早的回复').closest('li')).toHaveFocus()

    await user.click(screen.getByRole('button', { name: OTHER_CONVERSATION.title }))
    expect(await screen.findByText('其他会话的回复')).toBeVisible()
    expect(screen.queryByText('已保存的回复')).not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: '历史提问导航' }))
    await waitFor(() => expect(screen.getByRole('menuitem', { name: '问题 3' })).toBeVisible())
    expect(screen.queryByRole('menuitem', { name: '问题 1' })).not.toBeInTheDocument()
  })

  it('previews the hovered history marker, jumps on mouse click, and opens the list on tap', async () => {
    const user = userEvent.setup()
    mocks.getAgentConversations.mockResolvedValue([CONVERSATION])
    mocks.getAgentConversationHistory.mockResolvedValue({
      turns: [1, 2].map((id) => ({
        id, message: `提问 ${id}`, filename: null, context: {},
        response: { status: 'completed', answer: `回复 ${id}`, tool_calls: [], results: [] }, error: null,
      })),
      next_before: null,
    })
    await renderAt('/chat')

    const rail = await screen.findByRole('button', { name: '历史提问导航' })
    const first = rail.querySelector<HTMLElement>('[data-turn="chat-turn-1"]')!
    const second = rail.querySelector<HTMLElement>('[data-turn="chat-turn-2"]')!
    await user.hover(second)
    expect(await screen.findByRole('menuitem', { name: '提问 2' })).toHaveClass('ant-dropdown-menu-item-selected')
    await user.hover(first)
    expect(screen.getByRole('menuitem', { name: '提问 1' })).toHaveClass('ant-dropdown-menu-item-selected')
    await user.click(first)
    expect(rail).toHaveAttribute('aria-expanded', 'false')
    expect(screen.getByText('回复 1').closest('li')).toHaveFocus()

    await user.pointer([{ keys: '[TouchA>]', target: second }, { keys: '[/TouchA]', target: second }])
    expect(rail).toHaveAttribute('aria-expanded', 'true')
    expect(screen.getByText('回复 2').closest('li')).not.toHaveFocus()
    await user.click(await screen.findByRole('menuitem', { name: '提问 2' }))
    expect(screen.getByText('回复 2').closest('li')).toHaveFocus()
  })

  it('creates a local draft on New and saves its conversation on the first send', async () => {
    const user = userEvent.setup()
    const saved = [CONVERSATION]
    mocks.getAgentConversations.mockImplementation(async () => [...saved])
    agentSocket.chat.mockImplementation(async (request) => {
      if (request.create_conversation) saved.unshift({ ...OTHER_CONVERSATION, id: request.conversation_id })
      return { status: 'completed', answer: '收到。', tool_calls: [], results: [] }
    })
    await renderAt('/chat')
    await screen.findByRole('button', { name: CONVERSATION.title })
    await user.click(screen.getByRole('button', { name: '新对话' }))
    await user.click(screen.getByRole('button', { name: '新对话' }))
    expect(agentSocket.chat).not.toHaveBeenCalled()
    expect(within(screen.getByRole('list', { name: '历史会话' })).getAllByRole('listitem')).toHaveLength(1)

    const input = screen.getByRole('textbox', { name: '消息输入' })
    await user.type(input, '第一条消息')
    await user.click(screen.getByRole('button', { name: '发送' }))
    expect(await screen.findByRole('button', { name: OTHER_CONVERSATION.title })).toHaveAttribute('aria-current', 'true')
    const first = agentSocket.chat.mock.calls[0][0]
    expect(first.create_conversation).toBe(true)
    await user.type(input, '继续追问')
    await user.click(screen.getByRole('button', { name: '发送' }))
    const second = agentSocket.chat.mock.calls[1][0]
    expect(second.conversation_id).toBe(first.conversation_id)
    expect(second.create_conversation).toBeUndefined()
  })

  it('asks for confirmation and removes only the deleted conversation', async () => {
    const user = userEvent.setup()
    mocks.getAgentConversations.mockResolvedValue([CONVERSATION, OTHER_CONVERSATION])
    mocks.deleteAgentConversation.mockImplementationOnce(async () => {
      mocks.getAgentConversations.mockResolvedValue([OTHER_CONVERSATION])
    })
    await renderAt('/chat')
    const deleteButton = await screen.findByRole('button', { name: `删除会话 ${CONVERSATION.title}` })
    await user.click(deleteButton)
    await user.click(within(await screen.findByRole('dialog')).getByRole('button', { name: /取\s*消/ }))
    expect(mocks.deleteAgentConversation).not.toHaveBeenCalled()

    await user.click(deleteButton)
    await user.click(within(await screen.findByRole('dialog')).getByRole('button', { name: '确认删除' }))
    expect(mocks.deleteAgentConversation).toHaveBeenCalledExactlyOnceWith(CONVERSATION.id)
    await waitFor(() => expect(screen.queryByRole('button', { name: CONVERSATION.title })).not.toBeInTheDocument())
    expect(screen.getByRole('button', { name: OTHER_CONVERSATION.title })).toBeVisible()
    expect(screen.getByRole('heading', { name: '开始对话' })).toBeVisible()
  })

  it('collapses and expands the sidebar without removing the route layout', async () => {
    const user = userEvent.setup()
    await renderAt('/workspace')
    await screen.findByText('API 在线')

    expect(
      screen.getByRole('heading', { name: '变量选择', level: 2 }),
    ).toBeInTheDocument()
    const collapse = screen.getByRole('button', { name: '折叠侧边栏' })
    const catalogHeading = screen.getByRole('heading', { name: '数据集目录', level: 2 })
    expect(catalogHeading.parentElement).toContainElement(collapse)
    await user.click(collapse)

    const expand = screen.getByRole('button', { name: '展开侧边栏' })
    expect(expand).toHaveAttribute('aria-expanded', 'false')
    expect(expand).toHaveFocus()
    expect(
      screen.queryByRole('heading', { name: '变量选择', level: 2 }),
    ).not.toBeInTheDocument()
    expect(
      screen.getByRole('heading', { name: '数据视图', level: 1 }),
    ).toBeInTheDocument()

    await user.click(expand)
    expect(
      screen.getByRole('heading', { name: '变量选择', level: 2 }),
    ).toBeInTheDocument()
  })

  it('prevents selection during width drags and snaps to the sidebar rail near the left edge', async () => {
    const user = userEvent.setup()
    const widthKey = 'workspace-sidebar-width'
    localStorage.setItem(widthKey, '300')

    try {
      await renderAt('/workspace')
      await screen.findByText('API 在线')
      const sidebar = screen.getByRole('complementary')
      vi.spyOn(sidebar, 'getBoundingClientRect').mockReturnValue(new DOMRect(0, 44, 300, 800))
      const handle = screen.getByRole('separator', { name: '拖动调整侧栏宽度' })

      expect(fireEvent.pointerDown(handle, { pointerId: 1, isPrimary: true, button: 0, clientX: 298 })).toBe(false)
      fireEvent.pointerMove(handle, { pointerId: 1, clientX: 120 })
      expect(sidebar).toHaveStyle({ width: '200px' })
      fireEvent.pointerMove(handle, { pointerId: 1, clientX: 60 })
      expect(screen.getByRole('button', { name: '展开侧边栏' })).toBeVisible()
      fireEvent.pointerUp(handle, { pointerId: 1 })
      expect(screen.queryByRole('separator', { name: '拖动调整侧栏宽度' })).not.toBeInTheDocument()

      await user.click(screen.getByRole('button', { name: '展开侧边栏' }))
      expect(sidebar).toHaveStyle({ width: '300px' })
      expect(localStorage.getItem(widthKey)).toBe('300')
    } finally {
      localStorage.removeItem(widthKey)
    }
  })

  it.each([
    ['/workspace', '当前数据集', 'heading', '变量选择'],
    ['/chat', '当前数据上下文', 'button', '添加数据集'],
  ])('resizes and snaps the docked sidebar section on %s', async (path, title, contentRole, contentName) => {
    const user = userEvent.setup()
    await renderAt(path)
    await screen.findByText('API 在线')
    const sidebar = screen.getByRole('complementary')
    const toggle = within(sidebar).getByRole('button', { name: title })
    const section = toggle.closest('section')!
    const handle = within(section).getByRole('separator', { name: `调整${title}高度` })
    vi.spyOn(sidebar, 'getBoundingClientRect').mockReturnValue(new DOMRect(0, 44, 240, 800))
    const sectionBounds = vi.spyOn(section, 'getBoundingClientRect')
      .mockReturnValue(new DOMRect(0, 494, 240, 350))

    fireEvent.pointerDown(handle, { pointerId: 1, isPrimary: true, button: 0, clientY: 498 })
    fireEvent.pointerMove(handle, { pointerId: 1, clientY: 150 })
    expect(handle).toHaveAttribute('aria-valuenow', '75')
    fireEvent.pointerMove(handle, { pointerId: 1, clientY: 598 })
    fireEvent.pointerUp(handle, { pointerId: 1 })
    expect(handle).toHaveAttribute('aria-valuenow', '31')

    sectionBounds.mockReturnValue(new DOMRect(0, 594, 240, 250))
    fireEvent.pointerDown(handle, { pointerId: 1, isPrimary: true, button: 0, clientY: 598 })
    fireEvent.pointerMove(handle, { pointerId: 1, clientY: 800 })
    expect(toggle).toHaveAttribute('aria-expanded', 'false')
    expect(within(section).queryByRole(contentRole, { name: contentName })).not.toBeInTheDocument()
    fireEvent.pointerUp(handle, { pointerId: 1 })

    await user.click(toggle)
    expect(within(section).getByRole(contentRole, { name: contentName })).toBeVisible()
    expect(handle).toHaveAttribute('aria-valuenow', '31')
  })

  it('uses one keyboard-accessible divider for the workspace panels and restores its size', async () => {
    const user = userEvent.setup()
    mocks.getDatasetList.mockResolvedValue([{ dataset_id: DATASET_ID, filename: 'sample_climate.nc' }])

    await renderAt('/workspace')
    const list = await screen.findByRole('list', { name: '已上传数据集' })
    const handle = () => screen.getByRole('separator', { name: '调整当前数据集高度' })
    const sidebar = screen.getByRole('complementary')
    const toggle = within(sidebar).getByRole('button', { name: '当前数据集' })
    vi.spyOn(sidebar, 'getBoundingClientRect').mockReturnValue(new DOMRect(0, 44, 240, 800))
    vi.spyOn(toggle.closest('section')!, 'getBoundingClientRect').mockReturnValue(new DOMRect(0, 244, 240, 600))
    expect(within(sidebar).getAllByRole('separator').filter((element) =>
      element.getAttribute('aria-orientation') === 'horizontal')).toEqual([handle()])

    handle().focus()
    await user.keyboard('{End}{ArrowDown}')
    expect(handle()).toHaveAttribute('aria-valuenow', '73')
    await user.keyboard('{Home}')
    expect(toggle).toHaveAttribute('aria-expanded', 'false')
    expect(list).toBeVisible()
    await user.keyboard('{Enter}')
    expect(handle()).toHaveAttribute('aria-valuenow', '73')

    await user.click(screen.getByRole('button', { name: '折叠侧边栏' }))
    await user.click(screen.getByRole('button', { name: '展开侧边栏' }))
    expect(handle()).toHaveAttribute('aria-valuenow', '73')
  })
})
