import {
  createContext,
  useContext,
  useEffect,
  useRef,
  useState,
  type ChangeEvent,
  type ReactNode,
} from 'react'

import {
  ApiError,
  downloadDatasetFile,
  getDatasetMetadata,
  isAbortError,
  uploadDataset,
} from '../../api/client'
import type {
  DatasetMetadata,
  DatasetUploadResponse,
} from '../../api/types'

const ALLOWED_SUFFIXES = ['.nc', '.nc4', '.cdf']

export type DatasetPhase = 'idle' | 'uploading' | 'reading'

export interface DatasetError {
  code: string
  message: string
}

interface DatasetSessionValue {
  phase: DatasetPhase
  dataset: DatasetUploadResponse | null
  metadata: DatasetMetadata | null
  error: DatasetError | null
  pendingFileName: string | null
  isDownloading: boolean
  openFilePicker: () => void
  uploadFile: (file: File) => Promise<void>
  refreshMetadata: () => Promise<void>
  downloadDataset: () => Promise<void>
  dismissError: () => void
}

const DatasetSessionContext = createContext<DatasetSessionValue | null>(null)

function isSupportedNetcdfFile(file: File): boolean {
  const lowerName = file.name.toLowerCase()
  return ALLOWED_SUFFIXES.some((suffix) => lowerName.endsWith(suffix))
}

function toDatasetError(error: unknown): DatasetError {
  if (error instanceof ApiError) {
    return { code: error.code, message: error.message }
  }
  return {
    code: 'UNEXPECTED_ERROR',
    message: '操作失败，请稍后重试。',
  }
}

function triggerBrowserDownload(blob: Blob, filename: string): void {
  const objectUrl = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = objectUrl
  link.download = filename
  link.rel = 'noopener'
  document.body.appendChild(link)
  link.click()
  link.remove()
  window.setTimeout(() => URL.revokeObjectURL(objectUrl), 0)
}

export function DatasetSessionProvider({ children }: { children: ReactNode }) {
  const [phase, setPhase] = useState<DatasetPhase>('idle')
  const [dataset, setDataset] = useState<DatasetUploadResponse | null>(null)
  const [metadata, setMetadata] = useState<DatasetMetadata | null>(null)
  const [error, setError] = useState<DatasetError | null>(null)
  const [pendingFileName, setPendingFileName] = useState<string | null>(null)
  const [isDownloading, setIsDownloading] = useState(false)

  const fileInputRef = useRef<HTMLInputElement>(null)
  const requestVersion = useRef(0)
  const activeController = useRef<AbortController | null>(null)
  const downloadController = useRef<AbortController | null>(null)

  useEffect(() => {
    return () => {
      requestVersion.current += 1
      activeController.current?.abort()
      downloadController.current?.abort()
    }
  }, [])

  function openFilePicker(): void {
    fileInputRef.current?.click()
  }

  async function uploadFile(file: File): Promise<void> {
    if (!isSupportedNetcdfFile(file)) {
      setError({
        code: 'UNSUPPORTED_FILE_TYPE',
        message: '仅支持 .nc、.nc4 或 .cdf 格式的 NetCDF 文件。',
      })
      return
    }

    const currentVersion = requestVersion.current + 1
    requestVersion.current = currentVersion
    activeController.current?.abort()
    downloadController.current?.abort()
    downloadController.current = null
    setIsDownloading(false)

    const controller = new AbortController()
    activeController.current = controller
    setError(null)
    setDataset(null)
    setMetadata(null)
    setPendingFileName(file.name)
    setPhase('uploading')

    try {
      const uploaded = await uploadDataset(file, controller.signal)
      if (requestVersion.current !== currentVersion) {
        return
      }
      setDataset(uploaded)
      setPendingFileName(null)
      setPhase('reading')

      const result = await getDatasetMetadata(
        uploaded.dataset_id,
        controller.signal,
      )
      if (requestVersion.current !== currentVersion) {
        return
      }
      setMetadata(result)
    } catch (caught) {
      if (
        requestVersion.current !== currentVersion ||
        isAbortError(caught)
      ) {
        return
      }
      setError(toDatasetError(caught))
      setPendingFileName(null)
    } finally {
      if (requestVersion.current === currentVersion) {
        setPhase('idle')
        if (activeController.current === controller) {
          activeController.current = null
        }
      }
    }
  }

  async function refreshMetadata(): Promise<void> {
    if (!dataset || phase !== 'idle') {
      return
    }

    const currentVersion = requestVersion.current + 1
    requestVersion.current = currentVersion
    activeController.current?.abort()
    const controller = new AbortController()
    activeController.current = controller

    setError(null)
    setMetadata(null)
    setPhase('reading')

    try {
      const result = await getDatasetMetadata(
        dataset.dataset_id,
        controller.signal,
      )
      if (requestVersion.current !== currentVersion) {
        return
      }
      setMetadata(result)
    } catch (caught) {
      if (
        requestVersion.current !== currentVersion ||
        isAbortError(caught)
      ) {
        return
      }
      setError(toDatasetError(caught))
    } finally {
      if (requestVersion.current === currentVersion) {
        setPhase('idle')
        if (activeController.current === controller) {
          activeController.current = null
        }
      }
    }
  }

  async function downloadDataset(): Promise<void> {
    if (!dataset || isDownloading) {
      return
    }

    downloadController.current?.abort()
    const controller = new AbortController()
    downloadController.current = controller
    setIsDownloading(true)
    setError(null)

    try {
      const blob = await downloadDatasetFile(
        dataset.dataset_id,
        controller.signal,
      )
      if (downloadController.current === controller) {
        triggerBrowserDownload(blob, dataset.filename)
      }
    } catch (caught) {
      if (!isAbortError(caught)) {
        setError(toDatasetError(caught))
      }
    } finally {
      if (downloadController.current === controller) {
        downloadController.current = null
        setIsDownloading(false)
      }
    }
  }

  function handleFileInputChange(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0]
    event.target.value = ''
    if (file) {
      void uploadFile(file)
    }
  }

  function dismissError(): void {
    setError(null)
  }

  const value: DatasetSessionValue = {
    phase,
    dataset,
    metadata,
    error,
    pendingFileName,
    isDownloading,
    openFilePicker,
    uploadFile,
    refreshMetadata,
    downloadDataset,
    dismissError,
  }

  return (
    <DatasetSessionContext.Provider value={value}>
      {children}
      <input
        ref={fileInputRef}
        className="sr-only"
        type="file"
        accept=".nc,.nc4,.cdf"
        aria-label="选择 NetCDF 文件"
        tabIndex={-1}
        onChange={handleFileInputChange}
      />
    </DatasetSessionContext.Provider>
  )
}

export function useDatasetSession(): DatasetSessionValue {
  const value = useContext(DatasetSessionContext)
  if (!value) {
    throw new Error(
      'useDatasetSession must be used within DatasetSessionProvider.',
    )
  }
  return value
}
