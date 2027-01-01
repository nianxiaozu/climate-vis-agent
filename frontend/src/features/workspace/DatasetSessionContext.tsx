import {
  createContext,
  useContext,
  useEffect,
  useRef,
  useState,
  type ChangeEvent,
  type ReactNode,
} from 'react'
import { useLocation } from 'react-router-dom'

import {
  ApiError,
  deleteDataset as deleteDatasetRequest,
  downloadDatasetFile,
  getDatasetList,
  getDatasetMetadata,
  isAbortError,
  savePreprocess,
  uploadDataset,
} from '../../api/client'
import type {
  DatasetItem,
  DatasetMetadata,
  PreprocessRequest,
} from '../../api/types'
import { triggerBrowserDownload } from '../../components/common/triggerBrowserDownload'

const ALLOWED_SUFFIXES = ['.nc', '.nc4', '.cdf']

export type DatasetPhase = 'idle' | 'uploading' | 'reading'

export interface DatasetError {
  code: string
  message: string
}

interface DatasetSessionValue {
  phase: DatasetPhase
  dataset: DatasetItem | null
  datasets: DatasetItem[]
  metadata: DatasetMetadata | null
  error: DatasetError | null
  pendingFileName: string | null
  isDownloading: boolean
  isDeleting: boolean
  isDatasetListLoading: boolean
  isDatasetPickerOpen: boolean
  openDatasetPicker: () => void
  closeDatasetPicker: () => void
  openFilePicker: () => void
  uploadFile: (file: File) => Promise<void>
  savePreprocessedDataset: (datasetId: string, body: PreprocessRequest) => Promise<DatasetItem>
  saveExportedDataset: (file: File) => Promise<DatasetItem>
  selectDataset: (item: DatasetItem) => Promise<void>
  refreshMetadata: () => Promise<void>
  downloadDataset: () => Promise<void>
  deleteDataset: (datasetId: string) => Promise<boolean>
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

/** 同一类操作只保留最后一个请求，取消和判断过期共用 AbortSignal。 */
function useRequestController() {
  const current = useRef<AbortController | null>(null)
  useEffect(() => () => current.current?.abort(), [])

  function cancel() {
    current.current?.abort()
    current.current = null
  }

  function start() {
    cancel()
    current.current = new AbortController()
    return current.current.signal
  }

  return { start, cancel }
}

export function DatasetSessionProvider({ children }: { children: ReactNode }) {
  const { pathname } = useLocation()
  const showCatalog = /^\/(workspace|chat)\/?$/i.test(pathname)
  const [phase, setPhase] = useState<DatasetPhase>('idle')
  const [dataset, setDataset] = useState<DatasetItem | null>(null)
  const [datasets, setDatasets] = useState<DatasetItem[]>([])
  const [metadata, setMetadata] = useState<DatasetMetadata | null>(null)
  const [error, setError] = useState<DatasetError | null>(null)
  const [pendingFileName, setPendingFileName] = useState<string | null>(null)
  const [isDownloading, setIsDownloading] = useState(false)
  const [isDeleting, setIsDeleting] = useState(false)
  const [isDatasetListLoading, setIsDatasetListLoading] = useState(true)
  const [isDatasetPickerOpen, setIsDatasetPickerOpen] = useState(false)

  const fileInputRef = useRef<HTMLInputElement>(null)
  const catalogLoaded = useRef(false)
  const reading = useRequestController()
  const listing = useRequestController()
  const downloading = useRequestController()
  const deleting = useRequestController()

  useEffect(() => {
    if (showCatalog && !catalogLoaded.current) void fetchDatasetList()
  }, [showCatalog])

  function reportError(signal: AbortSignal, caught: unknown) {
    if (!signal.aborted && !isAbortError(caught)) {
      setError(toDatasetError(caught))
    }
  }

  async function fetchDatasetList(): Promise<void> {
    const signal = listing.start()
    setIsDatasetListLoading(true)
    try {
      const items = await getDatasetList(signal)
      if (!signal.aborted) {
        setDatasets(items)
        catalogLoaded.current = true
      }
    } catch (caught) {
      reportError(signal, caught)
    } finally {
      if (!signal.aborted) setIsDatasetListLoading(false)
    }
  }

  function openFilePicker(): void {
    fileInputRef.current?.click()
  }

  function registerDataset(item: DatasetItem) {
    setDatasets((items) => [item, ...items.filter(({ dataset_id }) => dataset_id !== item.dataset_id)])
    void fetchDatasetList()
    return item
  }

  async function savePreprocessedDataset(datasetId: string, body: PreprocessRequest) {
    return registerDataset(await savePreprocess(datasetId, body))
  }

  async function saveExportedDataset(file: File) {
    return registerDataset(await uploadDataset(file))
  }

  function openDatasetPicker(): void {
    setIsDatasetPickerOpen(true)
    if (!isDatasetListLoading) void fetchDatasetList()
  }

  async function uploadFile(file: File): Promise<void> {
    if (isDeleting) return
    if (!isSupportedNetcdfFile(file)) {
      setError({
        code: 'UNSUPPORTED_FILE_TYPE',
        message: '仅支持 .nc、.nc4 或 .cdf 格式的 NetCDF 文件。',
      })
      return
    }
    await loadDataset(file)
  }

  async function selectDataset(item: DatasetItem): Promise<void> {
    if (phase !== 'idle' || isDeleting) return
    if (dataset?.dataset_id === item.dataset_id && metadata) return
    await loadDataset(item)
  }

  async function refreshMetadata(): Promise<void> {
    if (dataset && phase === 'idle' && !isDeleting) {
      await loadDataset(dataset)
    }
  }

  async function loadDataset(source: File | DatasetItem): Promise<void> {
    const signal = reading.start()
    setError(null)
    // 同一数据集刷新时保留旧结构和分析输入，直到新结构返回。
    if (source instanceof File || source.dataset_id !== dataset?.dataset_id) {
      downloading.cancel()
      setIsDownloading(false)
      setMetadata(null)
    }

    try {
      let item: DatasetItem
      if (source instanceof File) {
        setDataset(null)
        setPendingFileName(source.name)
        setPhase('uploading')
        item = await uploadDataset(source, signal)
        if (signal.aborted) return
        void fetchDatasetList()
      } else {
        item = source
      }
      setPendingFileName(null)
      setDataset(item)
      setPhase('reading')
      const result = await getDatasetMetadata(item.dataset_id, signal)
      if (!signal.aborted) setMetadata(result)
    } catch (caught) {
      reportError(signal, caught)
    } finally {
      if (!signal.aborted) {
        setPendingFileName(null)
        setPhase('idle')
      }
    }
  }

  async function downloadDataset(): Promise<void> {
    if (!dataset || isDownloading || isDeleting) return
    const signal = downloading.start()
    setIsDownloading(true)
    setError(null)
    try {
      const blob = await downloadDatasetFile(dataset.dataset_id, signal)
      if (!signal.aborted) triggerBrowserDownload(blob, dataset.filename)
    } catch (caught) {
      reportError(signal, caught)
    } finally {
      if (!signal.aborted) setIsDownloading(false)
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

  async function deleteDataset(datasetId: string): Promise<boolean> {
    if (isDeleting || phase !== 'idle' || isDownloading) {
      return false
    }

    const signal = deleting.start()
    setIsDeleting(true)
    setError(null)
    try {
      await deleteDatasetRequest(datasetId, signal)
      if (signal.aborted) return false
      if (dataset?.dataset_id === datasetId) {
        setDataset(null)
        setMetadata(null)
      }
      setDatasets((items) => items.filter((item) => item.dataset_id !== datasetId))
      await fetchDatasetList()
      return true
    } catch (caught) {
      reportError(signal, caught)
      return false
    } finally {
      if (!signal.aborted) setIsDeleting(false)
    }
  }

  const value: DatasetSessionValue = {
    phase,
    dataset,
    datasets,
    metadata,
    error,
    pendingFileName,
    isDownloading,
    isDeleting,
    isDatasetListLoading,
    isDatasetPickerOpen,
    openDatasetPicker,
    closeDatasetPicker: () => setIsDatasetPickerOpen(false),
    openFilePicker,
    uploadFile,
    savePreprocessedDataset,
    saveExportedDataset,
    selectDataset,
    refreshMetadata,
    downloadDataset,
    deleteDataset,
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

export function useWorkspaceDatasetExport() {
  return useContext(DatasetSessionContext)?.saveExportedDataset
}
