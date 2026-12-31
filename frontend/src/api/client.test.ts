import { afterEach, describe, expect, it, vi } from 'vitest'

import {
  ApiError,
  deleteDataset,
  downloadDatasetFile,
  getApiHealth,
  getClimatology,
  getDatasetList,
  getDatasetMetadata,
  getEmd,
  getPeriod,
  getPowerSpectrum,
  getRegionalMean,
  getSummary,
  getVariableData,
  getWavelet,
  previewPreprocess,
  savePreprocess,
  sendAgentMessage,
  uploadDataset,
} from './client'
import type { DatasetItem, DatasetMetadata } from './types'

function jsonResponse(status: number, payload: unknown): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    json: vi.fn().mockResolvedValue(payload),
  } as unknown as Response
}

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('API client', () => {
  it('posts the message and current selection to the Agent chat endpoint', async () => {
    const body = {
      message: '识别周期',
      context: { dataset_id: 'a'.repeat(32), selection: { variable: 'tas', dimensions: { time: 'year' } } },
    }
    const signal = new AbortController().signal
    const response = { status: 'completed', answer: '已完成', tool_calls: [], results: [] }
    const fetchMock = vi.fn().mockResolvedValue(jsonResponse(200, response))
    vi.stubGlobal('fetch', fetchMock)

    await expect(sendAgentMessage(body, signal)).resolves.toEqual(response)
    expect(fetchMock).toHaveBeenCalledExactlyOnceWith('/api/v1/agent/chat', expect.objectContaining({
      method: 'POST', body: JSON.stringify(body), signal,
    }))
  })

  it.each([
    [getPowerSpectrum, 'power-spectrum'],
    [getWavelet, 'wavelet'],
    [getEmd, 'emd'],
    [getPeriod, 'period'],
    [getSummary, 'summary'],
  ] as const)('posts the time-series selection to its analysis endpoint', async (request, tool) => {
    const body = {
      selection: { variable: 'tas', dimensions: { time: 'year' }, time_range: [2000, 2010] as [number, number], reduce_dims: ['lat', 'lon'] },
    }
    const signal = new AbortController().signal
    const fetchMock = vi.fn().mockResolvedValue(jsonResponse(200, {}))
    vi.stubGlobal('fetch', fetchMock)
    await request('a/b', body, signal)
    expect(fetchMock).toHaveBeenCalledExactlyOnceWith(`/api/v1/datasets/a%2Fb/analysis/${tool}`,
      expect.objectContaining({ method: 'POST', body: JSON.stringify(body), signal }))
  })

  it('explains when an older wavelet endpoint rejects the global significance method', async () => {
    const errors = [{ type: 'extra_forbidden', loc: ['body', 'sigtest_global'] }]
    const fetchMock = vi.fn().mockResolvedValue(jsonResponse(422, {
      error: { code: 'VALIDATION_ERROR', message: '请求参数校验失败。', details: { errors } },
    }))
    vi.stubGlobal('fetch', fetchMock)

    await expect(getWavelet('dataset-id', {
      selection: { variable: 'tas', dimensions: { time: 'year' } },
      sigtest_global: 'regular chi-square test',
    })).rejects.toMatchObject({
      status: 422,
      code: 'VALIDATION_ERROR',
      message: expect.stringContaining('可选择「时间平均检验」继续'),
      details: { errors },
    })
    expect(fetchMock).toHaveBeenCalledOnce()
  })

  it.each([
    [previewPreprocess, 'preprocess', 200],
    [savePreprocess, 'preprocess/save', 201],
  ] as const)('posts an ordered pipeline to its own action', async (action, path, status) => {
    const body = {
      selection: { variable: 'tas', dimensions: { time: 'date' } },
      operations: [{ op: 'detrend', params: { dim: 'date' } }, { op: 'anomaly', params: { dim: 'date' } }],
    }
    const fetchMock = vi.fn().mockResolvedValue(jsonResponse(status, {}))
    vi.stubGlobal('fetch', fetchMock)
    await action('a/b', body)
    expect(fetchMock).toHaveBeenCalledExactlyOnceWith(`/api/v1/datasets/a%2Fb/${path}`,
      expect.objectContaining({ method: 'POST', body: JSON.stringify(body) }))
  })

  it('checks the real health endpoint', async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValue(jsonResponse(200, { status: 'ok' }))
    vi.stubGlobal('fetch', fetchMock)

    await expect(getApiHealth()).resolves.toEqual({ status: 'ok' })
    expect(fetchMock).toHaveBeenCalledWith(
      '/api/v1/health',
      expect.objectContaining({ signal: undefined }),
    )
  })

  it('uploads the file as multipart FormData without overriding Content-Type', async () => {
    const payload: DatasetItem = {
      dataset_id: 'a'.repeat(32),
      filename: 'sample.nc',
    }
    const fetchMock = vi.fn().mockResolvedValue(jsonResponse(201, payload))
    vi.stubGlobal('fetch', fetchMock)
    const file = new File(['netcdf'], 'sample.nc', {
      type: 'application/x-netcdf',
    })
    const signal = new AbortController().signal

    await expect(uploadDataset(file, signal)).resolves.toEqual(payload)

    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit]
    expect(url).toBe('/api/v1/datasets/upload')
    expect(init.method).toBe('POST')
    expect(init.signal).toBe(signal)
    expect(init.body).toBeInstanceOf(FormData)
    expect(((init.body as FormData).get('file') as File).name).toBe('sample.nc')
    const headers = new Headers(init.headers)
    expect(headers.get('Accept')).toBe('application/json')
    expect(headers.has('Content-Type')).toBe(false)
  })

  it('loads the uploaded dataset list from the datalist endpoint', async () => {
    const payload: DatasetItem[] = [
      { dataset_id: 'a'.repeat(32), filename: 'sample.nc' },
      { dataset_id: 'b'.repeat(32), filename: 'other.nc' },
    ]
    const fetchMock = vi.fn().mockResolvedValue(jsonResponse(200, payload))
    vi.stubGlobal('fetch', fetchMock)

    await expect(getDatasetList()).resolves.toEqual(payload)
    expect(fetchMock).toHaveBeenCalledWith(
      '/api/v1/datasets/datalist',
      expect.objectContaining({ signal: undefined }),
    )
  })

  it('requests metadata from the encoded dataset path', async () => {
    const payload: DatasetMetadata = {
      filename: 'sample.nc',
      dimensions: { time: 2 },
      variables: [],
      coordinates: [],
      attributes: {},
    }
    const fetchMock = vi.fn().mockResolvedValue(jsonResponse(200, payload))
    vi.stubGlobal('fetch', fetchMock)

    await expect(getDatasetMetadata('dataset-id')).resolves.toEqual(payload)
    expect(fetchMock.mock.calls[0]?.[0]).toBe(
      '/api/v1/datasets/dataset-id',
    )
  })

  it('turns the backend error envelope into ApiError', async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      jsonResponse(422, {
        error: {
          code: 'INVALID_NETCDF_FILE',
          message: '上传文件不是可读取的 NetCDF 文件。',
          details: { dataset_id: 'a'.repeat(32) },
        },
      }),
    )
    vi.stubGlobal('fetch', fetchMock)

    const error = await getDatasetMetadata('a'.repeat(32)).catch(
      (caught: unknown) => caught,
    )

    expect(error).toBeInstanceOf(ApiError)
    expect(error).toMatchObject({
      status: 422,
      code: 'INVALID_NETCDF_FILE',
      message: '上传文件不是可读取的 NetCDF 文件。',
    })
  })

  it('converts a failed fetch into a typed network error', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockRejectedValue(new TypeError('Failed to fetch')),
    )

    await expect(getDatasetMetadata('dataset-id')).rejects.toMatchObject({
      status: 0,
      code: 'NETWORK_ERROR',
    })
  })

  it('downloads the original file as a Blob', async () => {
    const blob = new Blob(['netcdf bytes'], {
      type: 'application/x-netcdf',
    })
    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      status: 200,
      blob: vi.fn().mockResolvedValue(blob),
    } as unknown as Response)
    vi.stubGlobal('fetch', fetchMock)

    await expect(downloadDatasetFile('dataset-id')).resolves.toBe(blob)
    expect(fetchMock).toHaveBeenCalledWith(
      '/api/v1/datasets/download/dataset-id',
      expect.objectContaining({ signal: undefined }),
    )
  })

  it('deletes the selected dataset with a DELETE request', async () => {
    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      status: 204,
    } as unknown as Response)
    vi.stubGlobal('fetch', fetchMock)

    await expect(deleteDataset('dataset-id')).resolves.toBeUndefined()
    expect(fetchMock).toHaveBeenCalledWith(
      '/api/v1/datasets/delete/dataset-id',
      expect.objectContaining({ method: 'DELETE', signal: undefined }),
    )
  })

  it('posts Selection JSON to the climatology endpoint', async () => {
    const payload = {
      lat: [10, 20],
      lon: [100, 110],
      values: [[1, 2]],
      time_count: 2,
      units: 'K',
      long_name: 'temperature',
      cache_hit: true,
      cache_key: 'abc',
    }
    const fetchMock = vi.fn().mockResolvedValue(jsonResponse(200, payload))
    vi.stubGlobal('fetch', fetchMock)
    const signal = new AbortController().signal
    const body = {
      variable: 'temperature',
      dimensions: { time: 'year', lat: 'latitude', lon: 'longitude' },
      time_range: [2000, 2001] as [number, number],
    }

    await expect(getClimatology('dataset-id', body, signal)).resolves.toEqual(
      payload,
    )
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit]
    expect(url).toBe('/api/v1/datasets/dataset-id/climatology')
    expect(init.method).toBe('POST')
    expect(init.signal).toBe(signal)
    expect(new Headers(init.headers).get('Content-Type')).toBe(
      'application/json',
    )
    expect(JSON.parse(String(init.body))).toEqual(body)
  })

  it('posts variable-data requests including reduce_dims', async () => {
    const payload = {
      variable: 'temperature',
      dimensions: { time: 'year', lat: 'latitude' },
      dims: ['year'],
      coordinates: { year: [2000, 2001] },
      values: [1, 2],
      units: 'K',
      long_name: 'temperature',
      shape: [2],
      cache_hit: false,
      year: [2000, 2001],
    }
    const fetchMock = vi.fn().mockResolvedValue(jsonResponse(200, payload))
    vi.stubGlobal('fetch', fetchMock)
    const body = {
      variable: 'temperature',
      dimensions: { time: 'year', lat: 'latitude' },
      reduce_dims: ['latitude'],
    }

    await expect(getVariableData('dataset-id', body)).resolves.toEqual(payload)
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit]
    expect(url).toBe('/api/v1/datasets/dataset-id/variable-data?include_aliases=false')
    expect(JSON.parse(String(init.body))).toEqual(body)
  })

  it('posts Selection JSON to the regional-mean endpoint', async () => {
    const payload = {
      time: [2000, 2001],
      values: [1, 2],
      overall_mean: 1.5,
      units: 'K',
      long_name: 'temperature',
      climatology_cache_hit: false,
      cache_hit: false,
    }
    const fetchMock = vi.fn().mockResolvedValue(jsonResponse(200, payload))
    vi.stubGlobal('fetch', fetchMock)
    const body = {
      variable: 'temperature',
      dimensions: { time: 'year', lat: 'latitude', lon: 'longitude' },
    }

    await expect(getRegionalMean('dataset-id', body)).resolves.toEqual(
      payload,
    )
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit]
    expect(url).toBe('/api/v1/datasets/dataset-id/regional-mean')
    expect(JSON.parse(String(init.body))).toEqual(body)
  })
})
