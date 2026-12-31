import { ArrowDownOutlined, ArrowUpOutlined, DeleteOutlined, HolderOutlined, PlusOutlined, SaveOutlined } from '@ant-design/icons'
import { useEffect, useRef, useState } from 'react'

import { ApiError, previewPreprocess } from '../../../api/client'
import type { PreprocessRequest, PreprocessResponse } from '../../../api/types'
import { AppButton } from '../../../components/common/AppButton'
import { EmptyState } from '../../../components/common/EmptyState'
import type { SelectionBuildResult } from '../analysisSelection'
import { useDatasetSession } from '../DatasetSessionContext'
import { useWorkspaceAnalysis } from '../WorkspaceAnalysisContext'
import { RequestError } from '../WorkspaceRequestFeedback'
import {
  inputShape, isAvailable, isSpatial, newStep, OPERATORS, operatorNames, planPipeline,
  type Field, type InputShape, type Step,
} from './pipeline'
import { PreprocessResult } from './PreprocessResult'
import styles from './preprocess.module.css'
import { useRegrid } from './regrid'

function ParameterField({ field, value, onChange, placeholder = '选择维度', disabled }: {
  field: Field; value: string; onChange: (value: string) => void; placeholder?: string; disabled?: boolean
}) {
  return (
    <label>
      <span>{field.label}</span>
      {field.kind === 'select' ? (
        <select value={value} onChange={(e) => onChange(e.target.value)} disabled={disabled}>
          {!Object.hasOwn(field.options, value) && <option value={value} disabled>{value || placeholder}</option>}
          {Object.entries(field.options).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
        </select>
      ) : (
        <input type="number" min={field.min} max={field.max} step={field.integer ? 1 : 'any'} placeholder={field.placeholder}
          value={value} onChange={(e) => onChange(e.target.value)} />
      )}
    </label>
  )
}

function RegridFields({ catalog, values, update }: {
  catalog: ReturnType<typeof useRegrid>['catalog']
  values: Step['values']
  update: (values: Step['values']) => void
}) {
  const dataset = catalog.options.get(values.targetDataset)
  const datasets = Object.fromEntries([...catalog.options].map(([id, { filename }]) => [id, filename]))
  return (
    <>
      <ParameterField
        field={{ kind: 'select', key: 'targetDataset', label: '目标数据集', initial: '', options: datasets }}
        value={dataset?.dataset_id ?? ''} onChange={(targetDataset) => update({ targetDataset, targetLatDim: '', targetLonDim: '' })}
        placeholder={catalog.loading && !catalog.options.size ? '正在查找数据集…' : '选择目标数据集'}
        disabled={!catalog.options.size}
      />
      {(['lat', 'lon'] as const).map((role) => {
        const key = role === 'lat' ? 'targetLatDim' : 'targetLonDim'
        const label = role === 'lat' ? '纬度' : '经度'
        const options = Object.fromEntries(dataset?.[role].map(({ name, size }) => [name, `${name} (${size})`]) ?? [])
        const value = values[key] ?? ''
        return (
          <ParameterField key={key} field={{ kind: 'select', key, label: `目标${label}`, initial: '', options }}
            value={Object.hasOwn(options, value) ? value : ''} onChange={(dimension) => update({ [key]: dimension })}
            placeholder={dataset ? `选择${label}维度` : '请先选择数据集'} disabled={!dataset} />
        )
      })}
    </>
  )
}

function errorMessage(error: unknown) {
  if (!(error instanceof ApiError)) return error instanceof Error ? error.message : '预处理失败。'
  const index = error.details.operation_index
  const details = error.details.errors
  const first = Array.isArray(details) ? details[0] : null
  const reason = first && typeof first === 'object' && 'msg' in first ? String(first.msg) : ''
  return [typeof index === 'number' ? `第 ${index + 1} 步：` : '', error.message, reason].join('')
}

function PipelineActions({ datasetId, request, input }: {
  datasetId: string; request: PreprocessRequest | null; input: InputShape
}) {
  const { savePreprocessedDataset, isDeleting, phase } = useDatasetSession()
  const [busy, setBusy] = useState<'preview' | 'save' | null>(null)
  const [result, setResult] = useState<PreprocessResponse | null>(null)
  const [saved, setSaved] = useState('')
  const [error, setError] = useState('')
  const preview = useRef<AbortController | null>(null)
  useEffect(() => () => preview.current?.abort(), [])
  const disabled = !request || !!busy || isDeleting || phase !== 'idle'

  async function runPreview() {
    if (!request || disabled) return
    const controller = new AbortController()
    preview.current = controller
    setBusy('preview')
    setError('')
    try {
      const response = await previewPreprocess(datasetId, request, controller.signal)
      if (!controller.signal.aborted) setResult(response)
    } catch (caught) {
      if (!controller.signal.aborted) setError(errorMessage(caught))
    } finally {
      if (!controller.signal.aborted) setBusy(null)
    }
  }

  async function save() {
    if (!request || disabled) return
    setBusy('save')
    setError('')
    setSaved('')
    try {
      const item = await savePreprocessedDataset(datasetId, request)
      setSaved(item.filename)
    } catch (caught) {
      setError(errorMessage(caught))
    } finally {
      setBusy(null)
    }
  }

  return (
    <>
      <div className={styles.actions}>
        <AppButton onClick={() => void runPreview()} disabled={disabled} loading={busy === 'preview'}>运行预览</AppButton>
        <AppButton variant="primary" icon={<SaveOutlined />} onClick={() => void save()} disabled={disabled} loading={busy === 'save'}>另存为数据集</AppButton>
        {saved && <span role="status">已另存为 {saved}</span>}
      </div>
      {error && <RequestError message={error} />}
      {result && <PreprocessResult key={result.cache_key} result={result} mapping={input.mapping} numeric={input.numeric} />}
    </>
  )
}

function PipelineEditor({ datasetId, variable, input, selectionResult }: {
  datasetId: string; variable: string; input: InputShape; selectionResult: SelectionBuildResult
}) {
  const [steps, setSteps] = useState<Step[]>([])
  const nextId = useRef(1)
  const [dragId, setDragId] = useState<number | null>(null)
  const [dropId, setDropId] = useState<number | null>(null)
  const { catalog, targets, reload } = useRegrid(steps)
  const { cards, output, operations } = planPipeline(steps, input, targets)
  const candidates = operatorNames.filter((op) => isAvailable(op, output))
  const request = operations?.length && selectionResult.selection
    ? { selection: selectionResult.selection, operations }
    : null

  function updateStep(id: number, values: Step['values']) {
    setSteps((previous) => previous.map((step) => step.id === id
      ? { ...step, values: { ...step.values, ...values } }
      : step))
  }

  function move(id: number, to: number) {
    setSteps((previous) => {
      const from = previous.findIndex((step) => step.id === id)
      if (from === to || from < 0 || to < 0 || to >= previous.length) return previous
      const reordered = [...previous]
      const [card] = reordered.splice(from, 1)
      reordered.splice(to, 0, card)
      return reordered
    })
  }

  return (
    <div className={styles.editor}>
      <header className={styles.source}>
        <strong>{variable}</strong>
        <span>{input.axes.map((a) => `${a.name} (${a.size})`).join(' × ') || '标量'}</span>
      </header>
      <section className={styles.palette}>
        <h2>候选操作</h2>
        <div className={styles.candidates}>
          {candidates.map((op) => (
            <button type="button" key={op} aria-label={`添加${OPERATORS[op]}`}
              onClick={() => setSteps([...steps, newStep(nextId.current++, op, output)])}>
              {OPERATORS[op]} <PlusOutlined />
            </button>
          ))}
          {!candidates.length && <p className={styles.muted}>当前维度和数据类型没有可添加的操作。</p>}
        </div>
      </section>
      <section aria-label="处理步骤" className={styles.pipeline}>
        <h2>处理步骤</h2>
        {!cards.length && <p className={styles.empty}>从候选操作添加第一步</p>}
        <ol className={styles.steps}>
          {cards.map(({ step, fields, input: before, error }, index) => {
            const target = targets.get(step.id)
            const canRetry = target && 'error' in target && target.retryable && error === target.error
            return (
              <li key={step.id} className={dropId === step.id ? styles.dropTarget : ''}
                onDragOver={(e) => {
                  if (dragId !== null) {
                    e.preventDefault()
                    e.dataTransfer.dropEffect = 'move'
                    setDropId(step.id)
                  }
                }}
                onDrop={(e) => {
                  e.preventDefault()
                  if (dragId !== null) move(dragId, index)
                  setDragId(null)
                  setDropId(null)
                }}>
                <div className={styles.cardHeader}>
                  <span className={styles.grip} draggable title="拖动调整顺序"
                    onDragStart={(e) => {
                      e.dataTransfer.effectAllowed = 'move'
                      e.dataTransfer.setData('text/plain', String(step.id))
                      setDragId(step.id)
                    }}
                    onDragEnd={() => { setDragId(null); setDropId(null) }}>
                    <HolderOutlined />
                  </span>
                  <h3><span>{index + 1}.</span> {OPERATORS[step.op]}</h3>
                  <div className={styles.cardActions}>
                    <button type="button" aria-label="上移" disabled={index === 0} onClick={() => move(step.id, index - 1)}><ArrowUpOutlined /></button>
                    <button type="button" aria-label="下移" disabled={index === cards.length - 1} onClick={() => move(step.id, index + 1)}><ArrowDownOutlined /></button>
                    <button type="button" aria-label="移除步骤" onClick={() => setSteps(steps.filter((s) => s.id !== step.id))}><DeleteOutlined /></button>
                  </div>
                </div>
                {isSpatial(step.op) && <p className={styles.axes}>纬度 {before.mapping.lat ?? '—'} · 经度 {before.mapping.lon ?? '—'}</p>}
                {fields.length > 0 && <div className={styles.fields}>
                  {fields.map((field) => <ParameterField key={field.key} field={field} value={step.values[field.key] ?? field.initial}
                    onChange={(value) => updateStep(step.id, { [field.key]: value })} />)}
                  {step.op === 'regrid' && <RegridFields catalog={catalog} values={step.values} update={(values) => updateStep(step.id, values)} />}
                </div>}
                {canRetry ? <RequestError message={error} onRetry={reload} /> : error && <p className={styles.invalid} role="alert">{error}</p>}
              </li>
            )
          })}
        </ol>
      </section>
      {targets.size > 0 && catalog.failed && <RequestError message="部分目标数据集的结构读取失败。" onRetry={catalog.retry} />}
      {selectionResult.errors.length > 0 && <RequestError message={selectionResult.errors.join(' ')} />}
      <PipelineActions key={JSON.stringify(request)} datasetId={datasetId} request={request} input={input} />
    </div>
  )
}

export function PreprocessView() {
  const { dataset, metadata } = useDatasetSession()
  const { selectedVariable, roleMapping, selectionResult } = useWorkspaceAnalysis()
  if (!dataset || !metadata || !selectedVariable) return <EmptyState title={dataset ? '请先选择数据变量' : '请先选择数据集'} />
  return <PipelineEditor key={JSON.stringify([dataset.dataset_id, selectedVariable.name])} datasetId={dataset.dataset_id}
    variable={selectedVariable.name} input={inputShape(selectedVariable, metadata.coordinates, roleMapping)} selectionResult={selectionResult} />
}
