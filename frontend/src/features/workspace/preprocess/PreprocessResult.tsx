import { useMemo, useState } from 'react'

import type { PreprocessResponse, RoleKey } from '../../../api/types'
import { formatNumberValue } from '../chartOptions'
import { squeezeVariableData } from '../variableData'
import { VariablePreviewPlot } from '../WorkspaceResultView'
import { OPERATORS, type Operator } from './pipeline'
import styles from './preprocess.module.css'

export function PreprocessResult({ result, mapping, numeric, showOperations = false }: {
  result: PreprocessResponse
  mapping: Record<RoleKey, string | null>
  numeric: boolean
  showOperations?: boolean
}) {
  const [indices, setIndices] = useState<Record<string, number>>({})
  const data = useMemo(() => squeezeVariableData(result, result.dims.filter((_, i) => result.shape[i] === 1)), [result])
  // 保留最后两轴用于绘图。其余维度逐层索引原始结果，切片不会触发后端计算。
  const fixedCount = numeric ? Math.max(0, data.dims.length - 2) : data.dims.length
  const slice = useMemo(() => {
    let values = data.values
    for (const dim of data.dims.slice(0, fixedCount)) {
      if (Array.isArray(values)) values = values[indices[dim] ?? 0]
    }
    return { ...data, dims: data.dims.slice(fixedCount), shape: data.shape.slice(fixedCount), values }
  }, [data, fixedCount, indices])
  return (
    <section className={styles.result} aria-label="预处理结果">
      <h2>预处理结果</h2>
      {showOperations && (
        <p className={styles.muted}>
          {result.operations.map(({ op }) => OPERATORS[op as Operator] ?? op).join(' → ')}
        </p>
      )}
      {fixedCount > 0 && <div className={styles.fields}>
        {data.dims.slice(0, fixedCount).map((dim, i) => {
          const index = indices[dim] ?? 0
          return <label key={dim}>
            <span>{dim} 切片索引</span>
            <input type="number" min={0} max={data.shape[i] - 1} value={index}
              onChange={(event) => {
                const n = event.target.valueAsNumber
                if (Number.isInteger(n) && n >= 0 && n < data.shape[i]) setIndices({ ...indices, [dim]: n })
              }} />
            <small>{String(data.coordinates[dim][index] ?? '—')}</small>
          </label>
        })}
      </div>}
      {slice.dims.length ? <VariablePreviewPlot data={slice} mapping={mapping} /> : (
        <p>{data.variable} = <strong>{typeof slice.values === 'number' ? formatNumberValue(slice.values) : String(slice.values ?? '—')}</strong> {data.units}</p>
      )}
    </section>
  )
}
