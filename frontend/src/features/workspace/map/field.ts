import type { CoordinateValue } from '../../../api/types'

export interface SpatialField {
  lat: CoordinateValue[]
  lon: CoordinateValue[]
  values: (number | null)[][]
  units?: string | null
}

interface AxisPoint {
  coord: number
  index: number
}

// 保留原数组下标，支持降序纬度和非等距网格。
function axis(coords: CoordinateValue[], latitude: boolean) {
  const points: AxisPoint[] = []
  coords.forEach((coord, index) => {
    if (typeof coord === 'number' && Number.isFinite(coord)) points.push({ coord, index })
  })
  points.sort((a, b) => a.coord - b.coord)
  if (!points.length) return null

  const first = points[0].coord
  const last = points[points.length - 1].coord
  const left = points.length > 1 ? (points[1].coord - first) / 2 : 0.5
  const right = points.length > 1 ? (last - points[points.length - 2].coord) / 2 : 0.5
  let min = first - left
  let max = last + right
  if (latitude) {
    min = Math.max(-90, min)
    max = Math.min(90, max)
  } else if (max - min > 360) {
    min = first
    max = first + 360
  }
  if (max <= min) return null
  return { min, max, span: max - min, points }
}

export function prepareField({ lat, lon, values }: SpatialField) {
  const x = axis(lon, false)
  const y = axis(lat, true)
  if (!x || !y) return null
  let min = Infinity
  let max = -Infinity
  for (const row of y.points) {
    for (const col of x.points) {
      const value = values[row.index]?.[col.index]
      if (value == null || !Number.isFinite(value)) continue
      min = Math.min(min, value)
      max = Math.max(max, value)
    }
  }
  if (min === Infinity) return null
  return { x, y, min, max, values, ratio: x.span / y.span }
}

export type Grid = NonNullable<ReturnType<typeof prepareField>>

// 每个像素列/行仅定位一次，颜色插值和鼠标拾取使用相同的坐标变换。
function locate(points: AxisPoint[], coord: number) {
  let a = 0
  let b = points.length - 1
  while (b - a > 1) {
    const mid = Math.floor((a + b) / 2)
    if (points[mid].coord < coord) a = mid
    else b = mid
  }
  const start = points[a]
  const end = points[b]
  const gap = end.coord - start.coord
  const weight = gap ? Math.max(0, Math.min(1, (coord - start.coord) / gap)) : 0
  return { a: start.index, b: end.index, weight, nearest: weight < 0.5 ? start : end }
}

export function pick(grid: Grid, u: number, v: number) {
  const col = locate(grid.x.points, grid.x.min + u * grid.x.span).nearest
  const row = locate(grid.y.points, grid.y.max - v * grid.y.span).nearest
  return { lon: col.coord, lat: row.coord, value: grid.values[row.index][col.index] }
}

// Viridis 分级填色，等值带与图例共用相同的边界。
export const colors = [
  '#440154', '#481a6c', '#472f7d', '#414487',
  '#39568c', '#31688e', '#2a788e', '#23888e',
  '#1f988b', '#22a884', '#35b779', '#54c568',
  '#7ad151', '#a5db36', '#d2e21b', '#fde725',
]
const palette = colors.map((color) => parseInt(color.slice(1), 16))

function mix(a: number | null, b: number | null, t: number) {
  if (a == null) return b
  if (b == null) return a
  return a + (b - a) * t
}

export function paintBands(grid: Grid, image: ImageData) {
  const { x, y, min, max, values } = grid
  const { width, height, data } = image
  const columns = Array.from({ length: width }, (_, i) =>
    locate(x.points, x.min + ((i + 0.5) / width) * x.span),
  )
  for (let j = 0; j < height; j++) {
    const row = locate(y.points, y.max - ((j + 0.5) / height) * y.span)
    const lower = values[row.a]
    const upper = values[row.b]
    for (let i = 0; i < width; i++) {
      const col = columns[i]
      // 缺测格点保持空白，不跨掩膜填充。
      if (values[row.nearest.index][col.nearest.index] == null) continue
      const bottom = mix(lower[col.a], lower[col.b], col.weight)
      const top = mix(upper[col.a], upper[col.b], col.weight)
      const value = mix(bottom, top, row.weight)
      if (value == null) continue
      const t = min === max ? 0.5 : (value - min) / (max - min)
      const color = palette[Math.min(palette.length - 1, Math.max(0, Math.floor(t * palette.length)))]
      const offset = 4 * (j * width + i)
      data[offset] = color >> 16
      data[offset + 1] = (color >> 8) & 255
      data[offset + 2] = color & 255
      data[offset + 3] = 255
    }
  }
}

export function ticks(axis: Grid['x'], pixels: number, spacing: number) {
  const desired = axis.span / Math.max(1, Math.floor(pixels / spacing))
  const scale = 10 ** Math.floor(Math.log10(desired))
  const step = desired >= 30
    ? [30, 45, 60, 90, 120, 180, 360].find((n) => n >= desired)!
    : [1, 2, 2.5, 3, 4, 5, 6, 9, 10].find((n) => n * scale >= desired)! * scale
  const ticks = []
  for (let i = Math.ceil(axis.min / step); i <= Math.floor(axis.max / step); i++) {
    const value = Number((i * step).toPrecision(10))
    ticks.push({ value, percent: ((value - axis.min) / axis.span) * 100 })
  }
  return ticks
}
