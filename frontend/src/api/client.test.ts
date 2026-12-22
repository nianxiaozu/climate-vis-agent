import { afterEach, describe, expect, it, vi } from 'vitest'

import {
  ApiError,
  deleteDataset,
  downloadDatasetFile,
  getApiHealth,
  getDatasetList,
  getDatasetMetadata,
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
})
