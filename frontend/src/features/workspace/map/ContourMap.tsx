import { useEffect, useMemo, useRef, useState, type PointerEvent } from 'react'

import { formatNumberValue } from '../chartOptions'
import coastline from './coastline.json'
import { colors, paintBands, pick, prepareField, ticks, type Grid, type SpatialField } from './field'
import styles from './map.module.css'

function FieldCanvas({ grid }: { grid: Grid }) {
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
      paintBands(grid, image)
      context.putImageData(image, 0, 0)
    }
    const observer = new ResizeObserver(draw)
    observer.observe(canvas)
    return () => observer.disconnect()
  }, [grid])

  return <canvas ref={ref} aria-hidden="true" />
}

function Colorbar({ grid, width }: { grid: Grid; width: number }) {
  const { min, max } = grid
  const divisions = width < 230 ? 1 : width < 470 ? 2 : 4
  const stops = min === max ? [0.5] : Array.from({ length: divisions + 1 }, (_, i) => i / divisions)
  return (
    <div className={styles.scale} aria-label="色标">
      <div className={styles.bands}>
        {(min === max ? [colors[colors.length / 2]] : colors).map((color) => (
          <span key={color} style={{ background: color }} />
        ))}
      </div>
      {stops.map((t) => (
        <span className={styles.level} key={t} style={{ left: `${t * 100}%` }}>
          {formatNumberValue(min + t * (max - min))}
        </span>
      ))}
    </div>
  )
}

function MapPlot({ grid, units }: { grid: Grid; units?: string | null }) {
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
    <div className={styles.figure}>
      <div className={styles.frame} ref={ref}
        style={{ aspectRatio: String(ratio), maxWidth: `${ratio * 660}px` }}>
        <FieldCanvas grid={grid} />
        <svg aria-hidden="true" viewBox={`${x.min} ${-y.max} ${x.span} ${y.span}`}>
          {[origin, origin + 360].map((shift) => (
            <path key={shift} transform={`translate(${shift} 0)`} d={coastline.path}
              fill="none" stroke="#151820" strokeWidth="0.9" vectorEffect="non-scaling-stroke" />
          ))}
        </svg>
        {ticks(x, width, 76).map(({ value, percent }) => (
          <span key={value} className={styles.lon} style={{ left: `${percent}%` }}>{value}°</span>
        ))}
        {ticks(y, width / ratio, 44).map(({ value, percent }) => (
          <span key={value} className={styles.lat} style={{ bottom: `${percent}%` }}>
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
            <b>value {formatNumberValue(sample.value, 6)} {sample.value == null ? '' : units}</b>
          </div>
        )}
      </div>
      <Colorbar grid={grid} width={width} />
    </div>
  )
}

export function ContourMap({ field, label }: { field: SpatialField; label: string }) {
  const grid = useMemo(() => prepareField(field), [field])
  if (!grid) return <p role="status">没有可绘制的数值</p>
  return (
    <div role="img" aria-label={label}>
      <MapPlot grid={grid} units={field.units} />
    </div>
  )
}
