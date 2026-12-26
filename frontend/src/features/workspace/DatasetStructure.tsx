import { DatabaseOutlined, FileTextOutlined, LoadingOutlined } from '@ant-design/icons'
import { useState } from 'react'

import { getVariableData, getVariablePreview } from '../../api/client'
import type { DatasetMetadata, JsonValue, VariableDataRequest, VariableMetadata } from '../../api/types'
import { useAbortableQuery } from './useAbortableQuery'
import { coordinateRequest, variableSize } from './variableData'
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

function formatCoordinatePreview(values: JsonValue[]) {
  const n = typeof values[0] === 'string' ? 1 : 3
  const sample = values.length > 2 * n
    ? [...values.slice(0, n), '…', ...values.slice(-n)]
    : values
  return sample.map((value) => formatValue(value).replace(/[T ]00:00:00(\.0+)?$/, '')).join(' ')
}

function formatVariablePreview(values: JsonValue, shape: number[], depth = 0): string {
  if (!Array.isArray(values) || depth === shape.length) return JSON.stringify(values)
  if (values.length === 0) return '[]'

  const items = values.map((value) => formatVariablePreview(value, shape, depth + 1))
  if (items.length < shape[depth]) {
    items.splice(Math.ceil(items.length / 2), 0, '…')
  }
  const separator = depth === shape.length - 1 ? ', ' : `,\n${' '.repeat(depth + 1)}`
  return `[${items.join(separator)}]`
}

type ArrayPreviewRequest =
  | { coordinate: string; selection: VariableDataRequest }
  | { variable: string }

async function loadArrayPreview(datasetId: string, request: ArrayPreviewRequest, signal: AbortSignal) {
  if ('coordinate' in request) {
    const { coordinates } = await getVariableData(datasetId, request.selection, signal)
    return formatCoordinatePreview(coordinates[request.coordinate] ?? []) || '[]'
  }

  const { shape, values } = await getVariablePreview(datasetId, request.variable, signal)
  return `${formatVariablePreview(values, shape)}\nshape=(${shape.join(', ')})`
}

function ArrayRow({
  item, datasetId, coordinatesOf,
}: {
  item: VariableMetadata
  datasetId: string
  coordinatesOf?: VariableMetadata[]
}) {
  const [expanded, setExpanded] = useState(false)
  const [request, setRequest] = useState<ArrayPreviewRequest | null>(null)
  const query = useAbortableQuery(datasetId, request, loadArrayPreview)
  const { name, dimensions, dtype, attributes } = item
  const actualRange = attributes.actual_range
  const unit = typeof attributes.units === 'string' ? attributes.units : ''
  const longName = typeof attributes.long_name === 'string' ? attributes.long_name : ''
  const description = coordinatesOf && Array.isArray(actualRange)
    ? actualRange.map(formatValue).join(' … ')
    : longName
  const summary = [description, unit].filter(Boolean).join(' · ')
  const selection = coordinatesOf && coordinateRequest(item, coordinatesOf)
  const source = coordinatesOf ? selection && { coordinate: name, selection } : { variable: name }
  const count = `[${variableSize(item)} values with dtype=${dtype}]`
  const previewLabel = coordinatesOf ? '坐标值' : '数据'
  const action = `${query.error ? '重试读取' : request ? '收起' : '查看'}${previewLabel}`

  return (
    <div className={styles.arrayRow}>
      <div className={styles.arrayLine}>
        <strong title={name}>{name}</strong>
        <span>({dimensions.join(', ')})</span>
        <code>{dtype}</code>
        <span className={styles.arrayPreview} title={summary}>
          {summary || (!expanded && count)}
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
              aria-expanded={Boolean(request)}
              disabled={query.loading}
              onClick={() => query.error ? query.reload() : setRequest(request ? null : source)}
            >
              {query.loading ? <LoadingOutlined /> : <DatabaseOutlined />}
            </button>
          )}
        </div>
      </div>
      {(expanded || request) && (
        <div className={styles.arrayDetails}>
          {expanded && (
            <>
              <code>{count}</code>
              <Attributes items={attributes} />
            </>
          )}
          {request && (
            <div className={styles.arrayData}>
              {query.loading && <span role="status">正在读取{previewLabel}…</span>}
              {query.error && <span role="alert">{query.error.message}</span>}
              {query.data !== null && <pre>{query.data}</pre>}
            </div>
          )}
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
