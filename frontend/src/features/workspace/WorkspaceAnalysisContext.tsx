import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from 'react'

import type { RoleKey, VariableMetadata } from '../../api/types'
import {
  EMPTY_RANGE_FORM,
  type RangeFormValues,
} from './analysisSelection'
import { useDatasetSession } from './DatasetSessionContext'
import {
  determineVariableBranch,
  emptyRoleMapping,
  inferDimensionMapping,
  validateRoleMapping,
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
  const lastDatasetIdRef = useRef<string | null>(null)

  const variables = metadata?.variables ?? []
  const selectedVariable = useMemo(
    () =>
      selectionDatasetId === (dataset?.dataset_id ?? null) &&
      selectedVariableName
        ? (variables.find(
            (variable) => variable.name === selectedVariableName,
          ) ?? null)
        : null,
    [dataset?.dataset_id, selectedVariableName, selectionDatasetId, variables],
  )
  const inference = useMemo(
    () =>
      selectedVariable
        ? inferDimensionMapping(selectedVariable.dimensions)
        : null,
    [selectedVariable],
  )
  const mappingValidation = useMemo(
    () =>
      validateRoleMapping(roleMapping, selectedVariable?.dimensions ?? []),
    [roleMapping, selectedVariable],
  )
  const branch = useMemo(
    () =>
      selectedVariable
        ? determineVariableBranch(selectedVariable.dimensions, roleMapping)
        : null,
    [selectedVariable, roleMapping],
  )

  // 数据集切换或 metadata 中已不存在当前变量时重置角色映射与范围；
  // 不自动替用户选变量，同一数据集刷新 metadata 且变量仍存在时保留输入。
  useEffect(() => {
    const datasetId = dataset?.dataset_id ?? null
    const list = metadata?.variables ?? []
    if (lastDatasetIdRef.current !== datasetId) {
      lastDatasetIdRef.current = datasetId
      setSelectedVariableName(null)
      setSelectionDatasetId(datasetId)
      setRoleMapping(emptyRoleMapping())
      setRanges(EMPTY_RANGE_FORM)
      return
    }
    if (
      selectedVariableName !== null &&
      !list.some((variable) => variable.name === selectedVariableName)
    ) {
      setSelectedVariableName(null)
      setRoleMapping(emptyRoleMapping())
      setRanges(EMPTY_RANGE_FORM)
    }
  }, [dataset?.dataset_id, metadata, selectedVariableName])

  const selectVariable = useCallback(
    (name: string | null) => {
      const variable = name
        ? metadata?.variables.find((candidate) => candidate.name === name) ??
          null
        : null
      setSelectedVariableName(variable?.name ?? null)
      setSelectionDatasetId(variable ? (dataset?.dataset_id ?? null) : null)
      setRoleMapping(
        variable
          ? inferDimensionMapping(variable.dimensions).mapping
          : emptyRoleMapping(),
      )
      setRanges(EMPTY_RANGE_FORM)
    },
    [dataset?.dataset_id, metadata],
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
      mappingErrors: mappingValidation.errors,
      branch,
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
      mappingValidation.errors,
      branch,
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
