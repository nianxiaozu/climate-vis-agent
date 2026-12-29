import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from 'react'
import { useLocation } from 'react-router-dom'

import { getDatasetMetadata } from '../../api/client'
import type { DatasetItem, DatasetMetadata } from '../../api/types'
import { useDatasetSession } from '../workspace/DatasetSessionContext'
import { useAbortableQuery } from '../workspace/useAbortableQuery'
import { useDatasetAnalysis, useWorkspaceAnalysis, type DatasetAnalysisSnapshot, type DatasetAnalysisValue } from '../workspace/WorkspaceAnalysisContext'

interface DatasetEntry {
  dataset: DatasetItem
  initialMetadata?: DatasetMetadata | null
  initialAnalysis?: DatasetAnalysisSnapshot
}

interface DatasetControls {
  metadata: DatasetMetadata | null
  analysis: DatasetAnalysisValue
  loading: boolean
  error: string | null
  retry: () => void
}

interface ChatDataSelection {
  entries: DatasetEntry[]
  activeId: string | null
}

interface ChatDataValue extends ChatDataSelection {
  controls: Partial<Record<string, DatasetControls>>
  addDataset: (dataset: DatasetItem) => void
  activateDataset: (id: string) => void
  removeDataset: (id: string) => void
}

const ChatDataContext = createContext<ChatDataValue | null>(null)

function readMetadata(datasetId: string, _enabled: true, signal: AbortSignal) {
  return getDatasetMetadata(datasetId, signal)
}

function DatasetController({ entry, onChange }: {
  entry: DatasetEntry
  onChange: (id: string, controls: DatasetControls) => void
}) {
  const { dataset, initialMetadata, initialAnalysis } = entry
  const id = dataset.dataset_id
  const query = useAbortableQuery(id, initialMetadata ? null : true, readMetadata)
  const metadata = query.data ?? initialMetadata ?? null
  const analysis = useDatasetAnalysis(id, metadata, initialAnalysis)
  const { loading, error, reload } = query

  useEffect(() => {
    onChange(id, { metadata, analysis, loading, error: error?.message ?? null, retry: reload })
  }, [id, metadata, analysis, loading, error, reload, onChange])

  return null
}

export function ChatDataProvider({ children }: { children: ReactNode }) {
  const { pathname } = useLocation()
  const { dataset, metadata } = useDatasetSession()
  const { snapshot } = useWorkspaceAnalysis()
  const workspaceId = useRef<string | null>(null)
  const [selection, setSelection] = useState<ChatDataSelection>({ entries: [], activeId: null })
  const [controls, setControls] = useState<ChatDataValue['controls']>({})

  // Seed the Agent from the workspace when a dataset first becomes available there.
  useEffect(() => {
    if (pathname !== '/chat' || workspaceId.current === (dataset?.dataset_id ?? null)) return
    workspaceId.current = dataset?.dataset_id ?? null
    if (!dataset) return
    setSelection((previous) => previous.entries.some((entry) => entry.dataset.dataset_id === dataset.dataset_id)
      ? previous
      : {
          entries: [...previous.entries, { dataset, initialMetadata: metadata, initialAnalysis: snapshot }],
          activeId: dataset.dataset_id,
        })
  }, [pathname, dataset, metadata, snapshot])

  const register = useCallback((id: string, value: DatasetControls) => {
    setControls((previous) => ({ ...previous, [id]: value }))
  }, [])

  function addDataset(item: DatasetItem) {
    setSelection((previous) => ({
      activeId: item.dataset_id,
      entries: previous.entries.some((entry) => entry.dataset.dataset_id === item.dataset_id)
        ? previous.entries
        : [...previous.entries, item.dataset_id === dataset?.dataset_id
          ? { dataset: item, initialMetadata: metadata, initialAnalysis: snapshot }
          : { dataset: item }],
    }))
  }

  function activateDataset(id: string) {
    setSelection((previous) => ({ ...previous, activeId: id }))
  }

  function removeDataset(id: string) {
    setSelection((previous) => {
      const entries = previous.entries.filter((entry) => entry.dataset.dataset_id !== id)
      return {
        entries,
        activeId: previous.activeId === id ? entries.at(-1)?.dataset.dataset_id ?? null : previous.activeId,
      }
    })
    setControls((previous) => {
      const next = { ...previous }
      delete next[id]
      return next
    })
  }

  return (
    <ChatDataContext.Provider value={{ ...selection, controls, addDataset, activateDataset, removeDataset }}>
      {selection.entries.map((entry) => (
        <DatasetController key={entry.dataset.dataset_id} entry={entry} onChange={register} />
      ))}
      {children}
    </ChatDataContext.Provider>
  )
}

export function useChatData() {
  const data = useContext(ChatDataContext)
  if (!data) throw new Error('useChatData must be used within ChatDataProvider.')
  return data
}
