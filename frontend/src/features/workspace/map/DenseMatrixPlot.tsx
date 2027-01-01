import { useLayoutEffect, useRef, useState, type PointerEvent, type ReactNode } from 'react'

import type { CoordinateValue } from '../../../api/types'
import { ChartExport } from '../../../components/charts/ChartExport'
import type { ChartData } from '../../../components/charts/chartData'
import { formatNumberValue } from '../chartOptions'
import type { ColorScale } from './colorScale'
import { FieldColorbar } from './FieldAppearance'
import { rasterizeMatrix } from './matrixRaster'
import styles from './map.module.css'

interface Axis {
  name: string
  coordinates: CoordinateValue[]
}

function coordinateLabel(value: CoordinateValue, digits: number) {
  if (typeof value === 'number') return formatNumberValue(value, digits)
  return value?.replace(/T00:00:00(?:\.0+)?$/, '') ?? '—'
}

function ticks(axis: Axis, pixels: number, spacing: number) {
  const { coordinates } = axis
  const count = Math.min(coordinates.length, Math.max(2, Math.floor(pixels / spacing)))
  return Array.from({ length: count }, (_, i) => {
    const index = Math.round(i * (coordinates.length - 1) / (count - 1))
    return { index, percent: (index + 0.5) / coordinates.length * 100 }
  })
}

export function DenseMatrixPlot({
  x, y, values, units, scale, exportData, heading,
}: {
  x: Axis
  y: Axis
  values: (number | null)[][]
  units: string | null
  scale: ColorScale
  exportData: ChartData
  heading?: ReactNode
}) {
  const canvasRef = useRef<HTMLCanvasElement>(null)
  const rasterRef = useRef<ReturnType<typeof rasterizeMatrix> | null>(null)
  const [size, setSize] = useState({ width: 0, height: 0 })
  const [cursor, setCursor] = useState<{ sample: number; left: number; top: number } | null>(null)

  useLayoutEffect(() => {
    const canvas = canvasRef.current!
    function draw() {
      const width = canvas.clientWidth
      const height = canvas.clientHeight
      if (!width || !height) return
      const ratio = Math.min(window.devicePixelRatio, 2)
      canvas.width = Math.min(x.coordinates.length, Math.round(width * ratio))
      canvas.height = Math.min(y.coordinates.length, Math.round(height * ratio))
      const context = canvas.getContext('2d')!
      const image = context.createImageData(canvas.width, canvas.height)
      const raster = rasterizeMatrix(values, image, scale)
      context.putImageData(image, 0, 0)
      rasterRef.current = raster
      setSize({ width, height })
      setCursor(null)
    }

    draw()
    const observer = new ResizeObserver(draw)
    observer.observe(canvas)
    return () => observer.disconnect()
  }, [values, scale, x.coordinates.length, y.coordinates.length])

  function track(event: PointerEvent<HTMLCanvasElement>) {
    const raster = rasterRef.current
    if (!raster) return
    const { left, top, width, height } = event.currentTarget.getBoundingClientRect()
    const u = (event.clientX - left) / width
    const v = (event.clientY - top) / height
    const col = Math.min(raster.width - 1, Math.floor(u * raster.width))
    const row = Math.min(raster.height - 1, Math.floor(v * raster.height))
    const sample = raster.samples[row * raster.width + col]
    setCursor(sample >= 0 ? { sample, left: u * 100, top: v * 100 } : null)
  }

  const column = cursor ? cursor.sample % x.coordinates.length : 0
  const row = cursor ? Math.floor(cursor.sample / x.coordinates.length) : 0

  return (
    <ChartExport label="二维空间场热图" data={exportData} heading={heading}>
      <div className={styles.figure} role="img" aria-label="二维空间场热图">
      <div className={`${styles.frame} ${styles.matrixFrame}`} data-chart-outline>
        <canvas ref={canvasRef} aria-hidden="true" onPointerMove={track} onPointerLeave={() => setCursor(null)} />
        <span className={styles.matrixAxisY} data-chart-text>{y.name}</span>
        <span className={styles.matrixAxisX} data-chart-text>{x.name}</span>
        {size.width > 0 && ticks(x, size.width, 85).map(({ index, percent }) => (
          <span key={index} data-chart-text className={styles.lon} style={{ left: `${percent}%` }}>
            {coordinateLabel(x.coordinates[index], 2)}
          </span>
        ))}
        {size.height > 0 && ticks(y, size.height, 44).map(({ index, percent }) => (
          <span key={index} data-chart-text className={styles.lat} style={{ bottom: `${percent}%` }}>
            {coordinateLabel(y.coordinates[index], 2)}
          </span>
        ))}
        {cursor && (
          <div role="tooltip" className={styles.tooltip} style={{
            left: `${cursor.left}%`,
            top: `${cursor.top}%`,
            transform: `translate(${cursor.left > 50 ? 'calc(-100% - 8px)' : '8px'}, ${cursor.top > 50 ? 'calc(-100% - 8px)' : '8px'})`,
          }}>
            <div>{x.name} {coordinateLabel(x.coordinates[column], 6)}</div>
            <div>{y.name} {coordinateLabel(y.coordinates[row], 6)}</div>
            <b>value {formatNumberValue(values[row][column], 6)} {units}</b>
          </div>
        )}
      </div>
      <FieldColorbar scale={scale} width={size.width} />
      </div>
    </ChartExport>
  )
}
