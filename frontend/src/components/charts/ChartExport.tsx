import { ExportOutlined } from '@ant-design/icons'
import { Dropdown } from 'antd'
import { useRef, useState, type ReactNode } from 'react'

import { ApiError } from '../../api/client'
import { useWorkspaceDatasetExport } from '../../features/workspace/DatasetSessionContext'
import { AppButton } from '../common/AppButton'
import { triggerBrowserDownload } from '../common/triggerBrowserDownload'
import { chartCsv, chartNetcdf, type ChartData } from './chartData'
import { chartPng } from './chartImage'
import styles from './charts.module.css'

export function DataExportButton({ label, data, getPlot, getSharedColorbar }: {
  label: string
  data: ChartData
  getPlot?: () => HTMLElement | null
  getSharedColorbar?: () => HTMLElement | null
}) {
  const saveDataset = useWorkspaceDatasetExport()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [savedFile, setSavedFile] = useState('')
  const action = getPlot ? '导出' : '一键导出'
  const menuLabel = `${action} ${label}`
  const items = [
    ...(getPlot ? [{ key: 'png', label: '下载图片' }] : []),
    { key: 'nc', label: '导出为 NetCDF' },
    ...(saveDataset ? [{ key: 'workspace', label: '导出到工作区' }] : []),
    ...(getPlot ? [{ key: 'csv', label: '导出为 CSV' }] : []),
  ]

  async function exportData(format: string) {
    const plot = getPlot?.()
    if (busy || (format === 'png' && !plot)) return
    setBusy(true)
    setError('')
    setSavedFile('')
    try {
      const blob = format === 'png' && plot ? await chartPng(plot, getSharedColorbar?.())
        : format === 'csv' ? chartCsv(data) : chartNetcdf(data)
      const name = (data.filename ?? label).replace(/[/\\:*?"<>|\p{Cc}]/gu, '_').trim() || 'chart'
      if (format === 'workspace') {
        if (!saveDataset) return
        const item = await saveDataset(new File([blob], `${name}.nc`, { type: blob.type }))
        setSavedFile(item.filename)
      } else {
        triggerBrowserDownload(blob, `${name}.${format}`)
      }
    } catch (caught) {
      setError(caught instanceof ApiError ? caught.message : '导出失败，请重试。')
    } finally {
      setBusy(false)
    }
  }

  return (
    <>
      <div className={styles.exportBar}>
        <Dropdown menu={{ items, 'aria-label': menuLabel, onClick: ({ key }) => void exportData(key) }} trigger={['click']}>
          <AppButton size="small" icon={<ExportOutlined />} aria-label={menuLabel} autoInsertSpace={false} loading={busy}>
            {action}
          </AppButton>
        </Dropdown>
      </div>
      {error && <p className={styles.exportError} role="alert">{error}</p>}
      {savedFile && <p className={styles.exportStatus} role="status">已导出到工作区 · {savedFile}</p>}
    </>
  )
}

export function ChartExport({ label, data, children, heading, getSharedColorbar }: {
  label: string
  data?: ChartData
  children: ReactNode
  heading?: ReactNode
  getSharedColorbar?: () => HTMLElement | null
}) {
  const plot = useRef<HTMLDivElement>(null)
  return (
    <div className={styles.exportableChart}>
      {(heading || data) && (
        <div className={styles.chartHeader}>
          {heading && <div className={styles.chartHeading}>{heading}</div>}
          {data && (
            <div className={styles.chartActions}>
              <DataExportButton label={label} data={data} getPlot={() => plot.current} getSharedColorbar={getSharedColorbar} />
            </div>
          )}
        </div>
      )}
      <div ref={plot}>{children}</div>
    </div>
  )
}
