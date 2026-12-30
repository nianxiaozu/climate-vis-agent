import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from 'react'
import { useLocation } from 'react-router-dom'

import { ApiError, getDimensionMapping, saveDimensionMapping } from '../../api/client'
import type { DatasetMetadata, RoleKey, SavedDimensionMapping, VariableMetadata } from '../../api/types'
import {
  buildSelectionRequest,
  EMPTY_RANGE_FORM,
  type SelectionBuildResult,
  type RangeFormValues,
} from './analysisSelection'
import { useDatasetSession } from './DatasetSessionContext'
import {
  emptyRoleMapping,
  inferDimensionMapping,
  ROLE_KEYS,
  varyingDimensions,
  type DimensionInferenceResult,
} from './dimensionMapping'
import { useAbortableQuery } from './useAbortableQuery'

export type { RangeFormValues }

type RoleMapping = Record<RoleKey, string | null>

export interface DatasetAnalysisSnapshot {
  variable: string | null
  roleMapping: RoleMapping
  savedMapping: RoleMapping | null
  ranges: RangeFormValues
}

export interface DatasetAnalysisValue {
  snapshot: DatasetAnalysisSnapshot
  selectedVariableName: string | null
  selectedVariable: VariableMetadata | null
  roleMapping: RoleMapping
  inference: DimensionInferenceResult | null
  mappingErrors: string[]
  mappingLoading: boolean
  mappingReadError: string | null
  mappingSaveError: string | null
  mappingSaved: boolean
  mappingSaving: boolean
  canSaveMapping: boolean
  retryMapping: () => void
  saveMapping: () => Promise<void>
  selectionResult: SelectionBuildResult
  ranges: RangeFormValues
  selectVariable: (name: string | null) => void
  setRoleDimension: (role: RoleKey, dimension: string | null) => void
  updateRange: (field: keyof RangeFormValues, value: string) => void
  resetRanges: () => void
}

const WorkspaceAnalysisContext = createContext<DatasetAnalysisValue | null>(null)

interface SelectionFields {
  key: string | null
  roleMapping: RoleMapping
  savedMapping: RoleMapping | null
  loaded: SavedDimensionMapping | null
  ranges: RangeFormValues
}

function initialFields(key: string | null, roleMapping = emptyRoleMapping()): SelectionFields {
  return { key, roleMapping, savedMapping: null, loaded: null, ranges: EMPTY_RANGE_FORM }
}

function sameMapping(a: RoleMapping, b: RoleMapping) {
  return ROLE_KEYS.every((role) => a[role] === b[role])
}

function inferVariableDimensions(variable: VariableMetadata) {
  return inferDimensionMapping(
    varyingDimensions(variable),
    variable.dimensions.filter((_, index) => variable.shape[index] === 1),
  )
}

function applySavedMapping(inferred: RoleMapping, saved: SavedDimensionMapping['dimensions']): RoleMapping {
  if (!saved) return inferred
  const used = new Set(Object.values(saved))
  const mapping = emptyRoleMapping()
  for (const role of ROLE_KEYS) {
    const savedDim = saved[role]
    mapping[role] = savedDim !== undefined ? savedDim : used.has(inferred[role]) ? null : inferred[role]
  }
  return mapping
}

function readMapping(datasetId: string, params: { variable: string }, signal: AbortSignal) {
  return getDimensionMapping(datasetId, params.variable, signal)
}

export function WorkspaceAnalysisProvider({ children }: { children: ReactNode }) {
  const { dataset, metadata } = useDatasetSession()
  const analysis = useDatasetAnalysis(dataset?.dataset_id ?? null, metadata)
  return <WorkspaceAnalysisContext.Provider value={analysis}>{children}</WorkspaceAnalysisContext.Provider>
}

export function useDatasetAnalysis(
  datasetId: string | null,
  metadata: DatasetMetadata | null,
  initial?: DatasetAnalysisSnapshot,
) {
  const { pathname } = useLocation()
  const [selectedVariableName, setSelectedVariableName] = useState(initial?.variable ?? null)
  const [selectionDatasetId, setSelectionDatasetId] = useState(initial ? datasetId : null)
  const [fields, setFields] = useState<SelectionFields>(() => initial?.variable ? {
    ...initialFields(JSON.stringify([datasetId, initial.variable]), initial.roleMapping),
    savedMapping: initial.savedMapping,
    ranges: initial.ranges,
  } : initialFields(null))
  const [mappingSaving, setMappingSaving] = useState(false)
  const [saveError, setSaveError] = useState<{ key: string; message: string } | null>(null)

  const selectedVariable =
    selectionDatasetId === datasetId && selectedVariableName
      ? metadata?.variables.find((item) => item.name === selectedVariableName) ?? null
      : null
  const inference = useMemo(
    () => selectedVariable ? inferVariableDimensions(selectedVariable) : null,
    [selectedVariable],
  )
  const variableName = selectedVariable?.name
  const mappingKey = variableName ? JSON.stringify([datasetId, variableName]) : null
  // 页面切换时重新读取，确保 Agent 保存的更新能应用到已有选择。
  const mappingParams = useMemo(
    () => variableName ? { variable: variableName, pathname } : null,
    [variableName, pathname],
  )
  const mappingQuery = useAbortableQuery(datasetId ?? undefined, mappingParams, readMapping)
  const { roleMapping, ranges, savedMapping } = fields
  const mappingLoading = mappingQuery.loading || Boolean(mappingQuery.data && fields.loaded !== mappingQuery.data)
  const mappingSaved = savedMapping !== null && sameMapping(savedMapping, roleMapping)
  const selectionResult = useMemo(() => {
    const result = buildSelectionRequest({
      variable: selectedVariable?.name ?? null,
      dimensions: selectedVariable?.dimensions ?? [],
      mapping: roleMapping,
      ranges,
    })
    return mappingLoading ? { ...result, selection: null, errors: ['正在读取维度映射…'] } : result
  }, [selectedVariable, roleMapping, ranges, mappingLoading])

  useEffect(() => {
    const loaded = mappingQuery.data
    if (!loaded || !inference) return
    const latest = applySavedMapping(inference.mapping, loaded.dimensions)
    setFields((previous) => {
      if (previous.key !== mappingKey) return previous
      const baseline = previous.savedMapping ?? inference.mapping
      const next = { ...previous, loaded, savedMapping: loaded.dimensions === null ? null : latest }
      if (sameMapping(latest, baseline)) return next
      return {
        ...next,
        roleMapping: latest,
        ranges: {
          ...previous.ranges,
          ...(latest.time !== previous.roleMapping.time && { timeStart: '', timeEnd: '' }),
          ...(latest.lat !== previous.roleMapping.lat && { latMin: '', latMax: '' }),
          ...(latest.lon !== previous.roleMapping.lon && { lonMin: '', lonMax: '' }),
        },
      }
    })
  }, [mappingQuery.data, mappingKey, inference])

  const selectVariable = useCallback(
    (name: string | null) => {
      const variable = name ? metadata?.variables.find((candidate) => candidate.name === name) ?? null : null
      if ((variable?.name ?? null) === selectedVariableName && datasetId === selectionDatasetId) return
      setSelectedVariableName(variable?.name ?? null)
      setSelectionDatasetId(datasetId)
      setFields(variable
        ? initialFields(JSON.stringify([datasetId, variable.name]), inferVariableDimensions(variable).mapping)
        : initialFields(null))
      setSaveError(null)
    },
    [datasetId, metadata, selectedVariableName, selectionDatasetId],
  )
  useEffect(() => {
    const onlyVariable = metadata?.variables.length === 1 ? metadata.variables[0] : null
    if (onlyVariable) {
      selectVariable(onlyVariable.name)
    } else if (selectionDatasetId !== datasetId || (metadata && selectedVariableName && !selectedVariable)) {
      selectVariable(null)
    }
  }, [datasetId, selectionDatasetId, metadata, selectedVariableName, selectedVariable, selectVariable])

  const setRoleDimension = useCallback((role: RoleKey, dimension: string | null) => {
    setFields((previous) => ({ ...previous, roleMapping: { ...previous.roleMapping, [role]: dimension } }))
    setSaveError(null)
  }, [])

  const updateRange = useCallback((field: keyof RangeFormValues, value: string) => {
    setFields((previous) => ({ ...previous, ranges: { ...previous.ranges, [field]: value } }))
  }, [])

  const resetRanges = useCallback(() => {
    setFields((previous) => ({ ...previous, ranges: EMPTY_RANGE_FORM }))
  }, [])

  const canSaveMapping = Boolean(mappingKey) && !mappingLoading && !mappingSaving
    && !mappingSaved && selectionResult.mappingErrors.length === 0
  const reloadMapping = mappingQuery.reload
  const saveMapping = useCallback(async () => {
    if (!canSaveMapping || !datasetId || !variableName || !mappingKey) return
    setMappingSaving(true)
    setSaveError(null)
    try {
      await saveDimensionMapping(datasetId, variableName, roleMapping)
      setFields((previous) => previous.key === mappingKey ? { ...previous, savedMapping: roleMapping } : previous)
      reloadMapping()
    } catch (error) {
      setSaveError({
        key: mappingKey,
        message: error instanceof ApiError ? error.message : '保存维度映射失败，请重试。',
      })
    } finally {
      setMappingSaving(false)
    }
  }, [canSaveMapping, datasetId, variableName, mappingKey, roleMapping, reloadMapping])

  const mappingReadError = mappingQuery.error?.message ?? null
  const mappingSaveError = saveError?.key === mappingKey ? saveError?.message ?? null : null
  return useMemo<DatasetAnalysisValue>(() => ({
    snapshot: { variable: selectedVariable?.name ?? null, roleMapping, savedMapping, ranges },
    selectedVariableName,
    selectedVariable,
    roleMapping,
    inference,
    mappingErrors: selectionResult.mappingErrors,
    mappingLoading,
    mappingReadError,
    mappingSaveError,
    mappingSaved,
    mappingSaving,
    canSaveMapping,
    retryMapping: reloadMapping,
    saveMapping,
    selectionResult,
    ranges,
    selectVariable,
    setRoleDimension,
    updateRange,
    resetRanges,
  }), [
    selectedVariableName, selectedVariable, roleMapping, savedMapping, inference, selectionResult, ranges,
    mappingLoading, mappingReadError, mappingSaveError, mappingSaved, mappingSaving,
    canSaveMapping, reloadMapping, saveMapping, selectVariable, setRoleDimension, updateRange, resetRanges,
  ])

}

export function useWorkspaceAnalysis() {
  const value = useContext(WorkspaceAnalysisContext)
  if (!value) {
    throw new Error('useWorkspaceAnalysis must be used within WorkspaceAnalysisProvider.')
  }
  return value
}
