import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from 'react'

import type { RoleKey, VariableMetadata } from '../../api/types'
import {
  buildSelectionRequest,
  EMPTY_RANGE_FORM,
  type SelectionBuildResult,
  type RangeFormValues,
} from './analysisSelection'
import { useDatasetSession } from './DatasetSessionContext'
import {
  determineVariableBranch,
  emptyRoleMapping,
  inferDimensionMapping,
  type DimensionInferenceResult,
  type VariableBranchInfo,
} from './dimensionMapping'

export type { RangeFormValues }

interface WorkspaceAnalysisValue {
  selectedVariableName: string | null
  selectedVariable: VariableMetadata | null
  roleMapping: Record<RoleKey, string | null>
  inference: DimensionInferenceResult | null
  mappingErrors: string[]
  branch: VariableBranchInfo | null
  selectionResult: SelectionBuildResult
  ranges: RangeFormValues
  selectVariable: (name: string | null) => void
  setRoleDimension: (role: RoleKey, dimension: string | null) => void
  updateRange: (field: keyof RangeFormValues, value: string) => void
  resetRanges: () => void
}

const WorkspaceAnalysisContext = createContext<WorkspaceAnalysisValue | null>(
  null,
)

export function WorkspaceAnalysisProvider({ children }: { children: ReactNode }) {
  const { dataset, metadata } = useDatasetSession()
  const [selectedVariableName, setSelectedVariableName] = useState<string | null>(
    null,
  )
  const [selectionDatasetId, setSelectionDatasetId] = useState<string | null>(
    null,
  )
  const [roleMapping, setRoleMapping] = useState<
    Record<RoleKey, string | null>
  >(emptyRoleMapping)
  const [ranges, setRanges] = useState<RangeFormValues>(EMPTY_RANGE_FORM)
  const datasetId = dataset?.dataset_id ?? null

  const selectedVariable =
    selectionDatasetId === datasetId && selectedVariableName
      ? metadata?.variables.find((item) => item.name === selectedVariableName) ?? null
      : null
  const inference = useMemo(
    () =>
      selectedVariable
        ? inferDimensionMapping(selectedVariable.dimensions)
        : null,
    [selectedVariable],
  )
  const branch = useMemo(
    () =>
      selectedVariable
        ? determineVariableBranch(selectedVariable.dimensions, roleMapping)
        : null,
    [selectedVariable, roleMapping],
  )

  const selectionResult = useMemo(
    () => buildSelectionRequest({
      variable: selectedVariable?.name ?? null,
      dimensions: selectedVariable?.dimensions ?? [],
      mapping: roleMapping,
      ranges,
    }),
    [selectedVariable, roleMapping, ranges],
  )

  useEffect(() => {
    const switched = selectionDatasetId !== datasetId
    const removed = metadata && selectedVariableName && !selectedVariable
    if (switched || removed) {
      setSelectionDatasetId(datasetId)
      setSelectedVariableName(null)
      setRoleMapping(emptyRoleMapping())
      setRanges(EMPTY_RANGE_FORM)
    }
  }, [datasetId, selectionDatasetId, metadata, selectedVariableName, selectedVariable])

  const selectVariable = useCallback(
    (name: string | null) => {
      const variable = name
        ? metadata?.variables.find((candidate) => candidate.name === name) ??
          null
        : null
      setSelectedVariableName(variable?.name ?? null)
      setSelectionDatasetId(datasetId)
      setRoleMapping(
        variable
          ? inferDimensionMapping(variable.dimensions).mapping
          : emptyRoleMapping(),
      )
      setRanges(EMPTY_RANGE_FORM)
    },
    [datasetId, metadata],
  )

  const setRoleDimension = useCallback(
    (role: RoleKey, dimension: string | null) => {
      setRoleMapping((previous) => ({ ...previous, [role]: dimension }))
    },
    [],
  )

  const updateRange = useCallback(
    (field: keyof RangeFormValues, value: string) => {
      setRanges((previous) => ({ ...previous, [field]: value }))
    },
    [],
  )

  const resetRanges = useCallback(() => setRanges(EMPTY_RANGE_FORM), [])

  const value = useMemo<WorkspaceAnalysisValue>(
    () => ({
      selectedVariableName,
      selectedVariable,
      roleMapping,
      inference,
      mappingErrors: selectionResult.mappingErrors,
      branch,
      selectionResult,
      ranges,
      selectVariable,
      setRoleDimension,
      updateRange,
      resetRanges,
    }),
    [
      selectedVariableName,
      selectedVariable,
      roleMapping,
      inference,
      branch,
      selectionResult,
      ranges,
      selectVariable,
      setRoleDimension,
      updateRange,
      resetRanges,
    ],
  )

  return (
    <WorkspaceAnalysisContext.Provider value={value}>
      {children}
    </WorkspaceAnalysisContext.Provider>
  )
}

export function useWorkspaceAnalysis(): WorkspaceAnalysisValue {
  const value = useContext(WorkspaceAnalysisContext)
  if (!value) {
    throw new Error(
      'useWorkspaceAnalysis must be used within WorkspaceAnalysisProvider.',
    )
  }
  return value
}
