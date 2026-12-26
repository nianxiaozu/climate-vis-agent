import { useEffect, useMemo, useState } from 'react'

import { getDatasetMetadata, getVariableData } from '../../../api/client'
import type { DatasetItem, DatasetMetadata, VariableDataRequest, VariableMetadata } from '../../../api/types'
import { useDatasetSession } from '../DatasetSessionContext'
import { normalizeDimensionName, ROLE_ALIASES } from '../dimensionMapping'
import { useAbortableQuery } from '../useAbortableQuery'
import { coordinateRequest, isNumericDtype } from '../variableData'
import type { RegridTarget, Step } from './pipeline'

interface TargetAxis {
  name: string
  size: number
  request: VariableDataRequest
}

interface TargetDataset extends DatasetItem {
  lat: TargetAxis[]
  lon: TargetAxis[]
}

function coordinateRole({ name, attributes }: VariableMetadata) {
  const standardName = String(attributes.standard_name ?? '').trim().toLowerCase()
  const units = String(attributes.units ?? '').trim().toLowerCase()
  if (standardName === 'latitude' || /^degrees?_?n(?:orth)?$/.test(units)) return 'lat'
  if (standardName === 'longitude' || /^degrees?_?e(?:ast)?$/.test(units)) return 'lon'
  const dimension = normalizeDimensionName(name)
  return (['lat', 'lon'] as const).find((role) => ROLE_ALIASES[role].includes(dimension))
}

function targetDataset(item: DatasetItem, metadata: DatasetMetadata): TargetDataset | null {
  const axes = { lat: [] as TargetAxis[], lon: [] as TargetAxis[] }
  for (const coordinate of metadata.coordinates) {
    const role = coordinateRole(coordinate)
    if (!role || !coordinate.shape[0] || !isNumericDtype(coordinate.dtype)) continue
    const request = coordinateRequest(coordinate, metadata.variables)
    if (request) axes[role].push({ name: coordinate.name, size: coordinate.shape[0], request })
  }

  const spatialVariables = metadata.variables.filter(({ dimensions }) =>
    axes.lat.some(({ name }) => dimensions.includes(name)) &&
    axes.lon.some(({ name }) => dimensions.includes(name)),
  )
  if (!spatialVariables.length) return null
  const belongsToGrid = ({ name }: TargetAxis) => spatialVariables.some(({ dimensions }) => dimensions.includes(name))
  return { ...item, lat: axes.lat.filter(belongsToGrid), lon: axes.lon.filter(belongsToGrid) }
}

function useTargetCatalog(enabled: boolean) {
  const { datasets, dataset, isDatasetListLoading } = useDatasetSession()
  const sourceId = dataset?.dataset_id
  const candidates = useMemo(
    () => datasets.filter(({ dataset_id }) => dataset_id !== sourceId),
    [datasets, sourceId],
  )
  const [loaded, setLoaded] = useState(new Map<string, DatasetMetadata | null>())

  useEffect(() => {
    if (!enabled) return
    const missing = candidates.filter(({ dataset_id }) => !loaded.has(dataset_id))
    if (!missing.length) return
    const controller = new AbortController()
    void Promise.allSettled(missing.map(({ dataset_id }) => getDatasetMetadata(dataset_id, controller.signal)))
      .then((results) => {
        if (controller.signal.aborted) return
        setLoaded((previous) => {
          const next = new Map(previous)
          results.forEach((result, index) =>
            next.set(missing[index].dataset_id, result.status === 'fulfilled' ? result.value : null),
          )
          return next
        })
      })
    return () => controller.abort()
  }, [enabled, candidates, loaded])

  const options = useMemo(() => {
    const options = new Map<string, TargetDataset>()
    for (const item of candidates) {
      const data = loaded.get(item.dataset_id)
      const target = data && targetDataset(item, data)
      if (target) options.set(item.dataset_id, target)
    }
    return options
  }, [candidates, loaded])
  const loading = isDatasetListLoading || candidates.some(({ dataset_id }) => !loaded.has(dataset_id))
  const failed = candidates.some(({ dataset_id }) => loaded.get(dataset_id) === null)
  const retry = () => setLoaded((previous) => new Map([...previous].filter(([, data]) => data !== null)))
  return { options, loading, failed, retry, sourceId }
}

type GridRequest = [datasetId: string, lat: TargetAxis, lon: TargetAxis]

async function loadGrids(_sourceId: string, selection: string, signal: AbortSignal) {
  const keys: string[] = JSON.parse(selection)
  const grids = await Promise.all(keys.map(async (key): Promise<[string, RegridTarget]> => {
    const [datasetId, latAxis, lonAxis]: GridRequest = JSON.parse(key)
    async function readAxis(axis: TargetAxis) {
      const { coordinates } = await getVariableData(datasetId, axis.request, signal)
      const values = coordinates[axis.name]
      if (values?.length !== axis.size || !values.every((value): value is number =>
        typeof value === 'number' && Number.isFinite(value),
      )) {
        throw new Error(`目标维度 ${axis.name} 缺少完整的数值坐标。`)
      }
      return values
    }
    try {
      const [lat, lon] = await Promise.all([readAxis(latAxis), readAxis(lonAxis)])
      return [key, { lat, lon }]
    } catch (error) {
      const reason = error instanceof Error ? error.message : '请重试。'
      return [key, { error: `读取目标网格失败。 ${reason}`, retryable: true }]
    }
  }))
  return new Map(grids)
}

export function useRegrid(steps: Step[]) {
  const regridSteps = steps.filter(({ op }) => op === 'regrid')
  const catalog = useTargetCatalog(regridSteps.length > 0)
  let datasetMessage = '请选择目标数据集。'
  if (!catalog.options.size) {
    datasetMessage = catalog.loading ? '正在查找可用的目标数据集…' : '暂无其他包含经纬度维度的多维数据集。'
  }
  const pending = new Map<number, string>()
  const targets = new Map<number, RegridTarget>()
  for (const { id, values } of regridSteps) {
    const dataset = catalog.options.get(values.targetDataset)
    if (!dataset) {
      targets.set(id, { error: values.targetDataset ? '目标数据集已不可用，请重新选择。' : datasetMessage })
      continue
    }
    const lat = dataset.lat.find(({ name }) => name === values.targetLatDim)
    const lon = dataset.lon.find(({ name }) => name === values.targetLonDim)
    if (lat && lon) {
      const request: GridRequest = [dataset.dataset_id, lat, lon]
      pending.set(id, JSON.stringify(request))
    } else {
      targets.set(id, { error: '请选择目标纬度和经度维度。' })
    }
  }
  // 按目标网格去重，调整步骤顺序或插值方法时复用已读坐标。
  const keys = [...new Set(pending.values())].sort()
  const query = useAbortableQuery(catalog.sourceId, keys.length ? JSON.stringify(keys) : null, loadGrids)
  for (const [id, key] of pending) {
    targets.set(id, query.data?.get(key) ?? { error: query.error?.message ?? '正在读取目标网格坐标…' })
  }
  return { catalog, targets, reload: query.reload }
}
