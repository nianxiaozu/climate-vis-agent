import { DatabaseOutlined, FileTextOutlined, LoadingOutlined } from '@ant-design/icons'
import { useState } from 'react'

import { getVariableData } from '../../api/client'
import type { DatasetMetadata, JsonValue, VariableMetadata } from '../../api/types'
import { useAbortableQuery } from './useAbortableQuery'
import styles from './workspace.module.css'

function formatValue(value: JsonValue): string {
  return typeof value === 'string' ? value : JSON.stringify(value)
}

function Attributes({ items }: { items: Record<string, JsonValue> }) {
  return (
    <dl className={styles.attributeList}>
      {Object.entries(items).map(([key, value]) => (
        <div key={key}>
          <dt>{key}</dt>
          <dd>{formatValue(value)}</dd>
        </div>
      ))}
    </dl>
  )
}

function sizeOf(variable: VariableMetadata) {
  return variable.shape.reduce((total, n) => total * n, 1)
}

function preview(values: JsonValue[]) {
  const n = typeof values[0] === 'string' ? 1 : 3
  const sample = values.length > 2 * n
    ? [...values.slice(0, n), '…', ...values.slice(-n)]
    : values
  return sample.map((value) => formatValue(value).replace(/[T ]00:00:00(\.0+)?$/, '')).join(' ')
}

// 元数据没有坐标数组。只在点击时读取含该轴的最小变量，其他轴先在服务端归约。
function coordinateRequest(axis: VariableMetadata, variables: VariableMetadata[]) {
  if (axis.dimensions.length !== 1 || axis.dimensions[0] !== axis.name) return null
  const source = variables
    .filter((v) => v.dimensions.includes(axis.name) &&
      (v.dimensions.length === 1 || /^(u?int|float)/.test(v.dtype)))
    .sort((a, b) => sizeOf(a) - sizeOf(b))[0]
  if (!source) return null
  return {
    variable: source.name,
    dimensions: {},
    reduce_dims: source.dimensions.filter((dim) => dim !== axis.name),
  }
}

function ArrayRow({
  item, datasetId, coordinatesOf,
}: {
  item: VariableMetadata
  datasetId: string
  coordinatesOf?: VariableMetadata[]
}) {
  const [expanded, setExpanded] = useState(false)
  const [request, setRequest] = useState<ReturnType<typeof coordinateRequest>>(null)
  const query = useAbortableQuery(datasetId, request, getVariableData)
  const { name, dimensions, dtype, attributes } = item
  const values = query.data?.coordinates[name]
  const actualRange = attributes.actual_range
  const unit = typeof attributes.units === 'string' ? attributes.units : ''
  const longName = typeof attributes.long_name === 'string' ? attributes.long_name : ''
  const description = coordinatesOf && Array.isArray(actualRange)
    ? actualRange.map(formatValue).join(' … ')
    : longName
  const summary = values ? preview(values) : [description, unit].filter(Boolean).join(' · ')
  const source = coordinatesOf && coordinateRequest(item, coordinatesOf)
  const count = `[${sizeOf(item)} values with dtype=${dtype}]`
  const action = values ? '收起坐标值' : query.error ? '重试读取坐标值' : '查看坐标值'

  return (
    <div className={styles.arrayRow}>
      <div className={styles.arrayLine}>
        <strong title={name}>{name}</strong>
        <span>({dimensions.join(', ')})</span>
        <code>{dtype}</code>
        <span className={styles.arrayPreview} title={summary} data-sampled={Boolean(values)}>
          {query.error ? <span role="alert">{query.error.message}</span> : summary || (!expanded && count)}
        </span>
        <div className={styles.rowActions}>
          <button
            type="button"
            title="查看属性与大小"
            aria-label={`${name} 属性与大小`}
            aria-expanded={expanded}
            onClick={() => setExpanded(!expanded)}
          >
            <FileTextOutlined />
          </button>
          {source && (
            <button
              type="button"
              title={action}
              aria-label={`${name} ${action}`}
              aria-pressed={Boolean(values)}
              disabled={query.loading}
              onClick={() => setRequest(values ? null : source)}
            >
              {query.loading ? <LoadingOutlined /> : <DatabaseOutlined />}
            </button>
          )}
        </div>
      </div>
      {expanded && (
        <div className={styles.arrayDetails}>
          <code>{count}</code>
          <Attributes items={attributes} />
        </div>
      )}
    </div>
  )
}

export function DatasetStructure({
  metadata, datasetId,
}: {
  metadata: DatasetMetadata
  datasetId: string
}) {
  const { dimensions, variables, coordinates, attributes } = metadata
  const names = [...new Set([...variables.flatMap((v) => v.dimensions), ...Object.keys(dimensions)])]
  const groups = [
    { label: 'Coordinates', rows: coordinates, sources: variables },
    { label: 'Data variables', rows: variables, sources: undefined },
  ]
  return (
    <section className={styles.notebook} aria-label="数据集结构">
      <div className={styles.datasetSignature}>
        <span>xarray.Dataset</span>
        <span>
          ({names.map((name, i) => (
            <span key={name}>{i > 0 && ', '}<b>{name}</b>: {dimensions[name]}</span>
          ))})
        </span>
      </div>
      {groups.map(({ label, rows, sources }) => (
        <details key={label} open={rows.length > 0}>
          <summary>{label} <small>({rows.length})</small></summary>
          <div>
            {rows.map((item) => (
              <ArrayRow key={item.name} item={item} datasetId={datasetId} coordinatesOf={sources} />
            ))}
          </div>
        </details>
      ))}
      <details open={Object.keys(attributes).length > 0}>
        <summary>Attributes <small>({Object.keys(attributes).length})</small></summary>
        <Attributes items={attributes} />
      </details>
    </section>
  )
}
