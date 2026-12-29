import { useId, useState, type FormEvent } from 'react'
import { Alert, Select } from 'antd'

import { ApiError } from '../../api/client'
import type { AgentPlotSelection, RoleKey } from '../../api/types'
import { AppButton } from '../../components/common/AppButton'
import { ROLE_KEYS, ROLE_LABELS } from '../workspace/dimensionMapping'
import { useChatData } from './ChatDataContext'
import { useChatSession } from './ChatSessionContext'
import styles from './chat.module.css'

export function PlotMappingForm({ plot, turnId, plotLabel, onClose }: {
  plot: AgentPlotSelection
  turnId: number
  plotLabel: string
  onClose?: () => void
}) {
  const id = useId()
  const { pending, historyLoading, resumePlot } = useChatSession()
  const { controls } = useChatData()
  const roles = ROLE_KEYS.filter((role) => plot.dimension_options?.[role]?.length)
  const requiredRoles = plot.required_roles ?? roles
  const [dimensions, setDimensions] = useState<Partial<Record<RoleKey, string | null>>>(() =>
    Object.fromEntries(roles.map((role) => [role, plot.selection.dimensions[role] ?? null])),
  )
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const disabled = pending || Boolean(historyLoading)
  const selected = roles.map((role) => dimensions[role]).filter(Boolean)
  const valid = requiredRoles.every((role) => dimensions[role]) && new Set(selected).size === selected.length

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!valid || disabled || submitting) return
    setSubmitting(true)
    setError(null)
    try {
      await resumePlot(turnId, {
        tool_call_id: plot.tool_call_id,
        dimensions,
        ...(onClose && { replace: true }),
      })
      const analysis = controls[plot.dataset_id]?.analysis
      if (analysis?.selectedVariable?.name === plot.selection.variable) analysis.retryMapping()
      onClose?.()
    } catch (failure) {
      setError(failure instanceof ApiError ? failure.message : '继续绘图失败，请重试。')
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <form className={styles.mappingForm} aria-labelledby={`${id}-title`} onSubmit={submit}>
      <header>
        <h3 id={`${id}-title`}>维度角色映射</h3>
        <p className={styles.muted}>{plotLabel} · {plot.selection.variable}</p>
      </header>
      <div className={styles.mappingFields}>
        {roles.map((role) => (
          <div className={styles.mappingField} key={role}>
            <label htmlFor={`${id}-${role}`}>
              {ROLE_LABELS[role]}{!requiredRoles.includes(role) && ' · 可选'}
            </label>
            <Select<string>
              id={`${id}-${role}`}
              size="small"
              allowClear
              aria-required={requiredRoles.includes(role)}
              placeholder="选择维度"
              value={dimensions[role] ?? undefined}
              disabled={disabled}
              options={plot.dimension_options?.[role]?.map((dim) => ({
                value: dim, label: dim,
                disabled: roles.some((other) => other !== role && dimensions[other] === dim),
              }))}
              onChange={(dim) => {
                setDimensions((previous) => ({ ...previous, [role]: dim ?? null }))
                setError(null)
              }}
            />
          </div>
        ))}
      </div>
      {error && <Alert type="error" showIcon title={error} />}
      <div className={styles.mappingActions}>
        <AppButton variant="primary" size="small" htmlType="submit"
          disabled={!valid || disabled} loading={submitting}>{onClose ? '保存并绘图' : '继续绘图'}</AppButton>
        {onClose && <AppButton size="small" disabled={submitting} onClick={onClose}>取消</AppButton>}
      </div>
    </form>
  )
}
