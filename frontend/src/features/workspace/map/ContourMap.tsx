import { useEffect, useRef, useState, type PointerEvent, type ReactNode } from 'react'

import { ChartExport } from '../../../components/charts/ChartExport'
import type { ChartData } from '../../../components/charts/chartData'
import { formatNumberValue } from '../chartOptions'
import coastline from './coastline.json'
import type { ColorScale } from './colorScale'
import { paintBands, pick, ticks, type Grid } from './field'
import { FieldColorbar } from './FieldAppearance'
import styles from './map.module.css'

function FieldCanvas({ grid, scale, significant }: { grid: Grid; scale: ColorScale; significant?: boolean[][] }) {
  const ref = useRef<HTMLCanvasElement>(null)
  useEffect(() => {
    const canvas = ref.current!
    const draw = () => {
      if (!canvas.clientWidth || !canvas.clientHeight) return
      // 两倍采样让普通屏幕上的色带边界也保持平滑。
      canvas.width = canvas.clientWidth * 2
      canvas.height = canvas.clientHeight * 2
      const context = canvas.getContext('2d')!
      const image = context.createImageData(canvas.width, canvas.height)
      paintBands(grid, image, scale)
      context.putImageData(image, 0, 0)
      if (significant) {
        // 每个屏幕小格只绘一点，密集网格缩小时仍保留零散的显著格点。
        const occupied = new Set<number>()
        const columns = Math.ceil(canvas.width / 8)
        context.fillStyle = '#151820'
        for (const row of grid.y.points) {
          const y = (grid.y.max - row.coord) / grid.y.span * canvas.height
          for (const col of grid.x.points) {
            if (!significant[row.index]?.[col.index]) continue
            const x = (col.coord - grid.x.min) / grid.x.span * canvas.width
            if (x < 0 || x >= canvas.width || y < 0 || y >= canvas.height) continue
            const key = Math.floor(y / 8) * columns + Math.floor(x / 8)
            if (occupied.has(key)) continue
            occupied.add(key)
            context.fillRect(x - 1, y - 1, 3, 3)
          }
        }
      }
    }
    const observer = new ResizeObserver(draw)
    observer.observe(canvas)
    return () => observer.disconnect()
  }, [grid, scale, significant])

  return <canvas ref={ref} aria-hidden="true" />
}

interface MapOptions {
  grid: Grid
  scale: ColorScale
  units?: string | null
  significant?: boolean[][]
  formatValue?: (value: number) => string
  showColorbar?: boolean
}

function MapPlot({ grid, scale, units, significant, formatValue, showColorbar = true }: MapOptions) {
  const ref = useRef<HTMLDivElement>(null)
  const [width, setWidth] = useState(0)
  const [cursor, setCursor] = useState<{ u: number; v: number } | null>(null)
  const { x, y, ratio } = grid
  useEffect(() => {
    const observer = new ResizeObserver(([entry]) => setWidth(entry.contentRect.width))
    observer.observe(ref.current!)
    return () => observer.disconnect()
  }, [])

  function track(event: PointerEvent<HTMLDivElement>) {
    const rect = event.currentTarget.getBoundingClientRect()
    setCursor({
      u: (event.clientX - rect.left) / rect.width,
      v: (event.clientY - rect.top) / rect.height,
    })
  }

  const sample = cursor && pick(grid, cursor.u, cursor.v)
  const centered = width < 400
  const dx = centered ? '-50%' : cursor && cursor.u > 0.5 ? 'calc(-100% - 10px)' : '10px'
  const dy = cursor && cursor.v > 0.5 ? 'calc(-100% - 10px)' : '10px'
  // 海岸线以 -180…180 为基准，平移相邻世界以适配 0…360 数据。
  const origin = 360 * Math.floor((x.min + 180) / 360)
  return (
    <div className={showColorbar ? styles.figure : `${styles.figure} ${styles.sharedScaleFigure}`}>
      <div className={styles.frame} ref={ref} data-chart-outline
        style={{ aspectRatio: String(ratio), maxWidth: `calc(var(--contour-map-max-height, 660px) * ${ratio})` }}>
        <FieldCanvas grid={grid} scale={scale} significant={significant} />
        <svg aria-hidden="true" data-chart-layer viewBox={`${x.min} ${-y.max} ${x.span} ${y.span}`}>
          {[origin, origin + 360].map((shift) => (
            <path key={shift} transform={`translate(${shift} 0)`} d={coastline.path}
              fill="none" stroke="#151820" strokeWidth="0.9" vectorEffect="non-scaling-stroke" />
          ))}
        </svg>
        {ticks(x, width, 76).map(({ value, percent }) => (
          <span key={value} data-chart-text className={styles.lon} style={{ left: `${percent}%` }}>{value}°</span>
        ))}
        {ticks(y, width / ratio, 44).map(({ value, percent }) => (
          <span key={value} data-chart-text className={styles.lat} style={{ bottom: `${percent}%` }}>
            {Math.abs(value)}°{value > 0 ? 'N' : value < 0 ? 'S' : ''}
          </span>
        ))}
        <div className={styles.tracker} onPointerMove={track} onPointerDown={track}
          onPointerLeave={() => setCursor(null)} />
        {cursor && sample && (
          <div role="tooltip" className={styles.tooltip} style={{
            left: centered ? '50%' : `${cursor.u * 100}%`,
            top: `${cursor.v * 100}%`,
            transform: `translate(${dx}, ${dy})`,
          }}>
            <div>lon {sample.lon}° · lat {sample.lat}°</div>
            <b>value {sample.value != null && formatValue ? formatValue(sample.value) : formatNumberValue(sample.value, 6)}
              {sample.value != null && !formatValue && units ? ` ${units}` : ''}</b>
          </div>
        )}
      </div>
      {showColorbar && <FieldColorbar scale={scale} width={width} />}
    </div>
  )
}

export function ContourMap({ label, exportData, heading, getSharedColorbar, ...options }: MapOptions & {
  label: string
  exportData: ChartData
  heading?: ReactNode
  getSharedColorbar?: () => HTMLElement | null
}) {
  return (
    <ChartExport label={label} data={exportData} heading={heading} getSharedColorbar={getSharedColorbar}>
      <div role="img" aria-label={label}><MapPlot {...options} /></div>
    </ChartExport>
  )
}
