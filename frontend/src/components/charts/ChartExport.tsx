import { ExportOutlined } from '@ant-design/icons'
import { Dropdown } from 'antd'
import { useRef, useState, type ReactNode } from 'react'

import { AppButton } from '../common/AppButton'
import { triggerBrowserDownload } from '../common/triggerBrowserDownload'
import { chartCsv, chartNetcdf, type ChartData } from './chartData'
import { chartPng } from './chartImage'
import styles from './charts.module.css'

const ITEMS = [
  { key: 'png', label: '下载图片' },
  { key: 'nc', label: '导出为 NetCDF' },
  { key: 'csv', label: '导出为 CSV' },
]

export function ChartExport({ label, data, children, getSharedColorbar }: {
  label: string
  data?: ChartData
  children: ReactNode
  getSharedColorbar?: () => HTMLElement | null
}) {
  const plot = useRef<HTMLDivElement>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  async function exportChart(format: string) {
    if (!plot.current || !data || busy) return
    setBusy(true)
    setError('')
    try {
      const blob = format === 'png' ? await chartPng(plot.current, getSharedColorbar?.())
        : format === 'nc' ? chartNetcdf(data) : chartCsv(data)
      const name = (data.filename ?? label).replace(/[/\\:*?"<>|\p{Cc}]/gu, '_').trim() || 'chart'
      triggerBrowserDownload(blob, `${name}.${format}`)
    } catch {
      setError('导出失败，请重试。')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className={styles.exportableChart}>
      {data && <div className={styles.exportBar}>
        <Dropdown menu={{ items: ITEMS, onClick: ({ key }) => void exportChart(key) }} trigger={['click']}>
          <AppButton size="small" icon={<ExportOutlined />} aria-label={`导出 ${label}`} autoInsertSpace={false} loading={busy}>
            导出
          </AppButton>
        </Dropdown>
      </div>}
      {error && <p className={styles.exportError} role="alert">{error}</p>}
      <div ref={plot}>{children}</div>
    </div>
  )
}
