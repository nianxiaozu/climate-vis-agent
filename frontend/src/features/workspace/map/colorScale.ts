export const COLOR_MAPS = {
  Viridis: [
    '#440154', '#481a6c', '#472f7d', '#414487',
    '#39568c', '#31688e', '#2a788e', '#23888e',
    '#1f988b', '#22a884', '#35b779', '#54c568',
    '#7ad151', '#a5db36', '#d2e21b', '#fde725',
  ],
  Plasma: ['#0d0887', '#6a00a8', '#b12a90', '#e16462', '#fca636', '#f0f921'],
  Inferno: ['#000004', '#420a68', '#932667', '#dd513a', '#fca50a', '#fcffa4'],
  Cividis: ['#00224e', '#35456c', '#666970', '#958f78', '#c8b866', '#fee838'],
  Coolwarm: ['#3b4cc0', '#7da0f9', '#c0d4f5', '#dddcdc', '#f5c4ad', '#e36c55', '#b40426'],
}

export type ColorMap = keyof typeof COLOR_MAPS

export interface ColorRange {
  min: number
  max: number
}

function interpolateColor(a: number, b: number, fraction: number) {
  return [16, 8, 0].reduce((rgb, shift) => {
    const start = (a >> shift) & 255
    const end = (b >> shift) & 255
    return rgb | (Math.round(start + (end - start) * fraction) << shift)
  }, 0)
}

export function createColorScale(range: ColorRange, colorMap: ColorMap, levels: number) {
  const stops = COLOR_MAPS[colorMap].map((color) => parseInt(color.slice(1), 16))
  const palette = Array.from({ length: levels }, (_, index) => {
    const position = index * (stops.length - 1) / (levels - 1)
    const start = Math.floor(position)
    return interpolateColor(stops[start], stops[Math.ceil(position)], position - start)
  })
  const bands = range.min === range.max ? [palette[Math.floor(levels / 2)]] : palette
  return {
    ...range,
    palette: bands,
    colors: bands.map((color) => '#' + color.toString(16).padStart(6, '0')),
  }
}

export type ColorScale = ReturnType<typeof createColorScale>

export function bandColor(value: number, { min, max, palette }: ColorScale) {
  if (value <= min) return palette[0]
  if (value >= max) return palette[palette.length - 1]
  const index = Math.floor((value - min) / (max - min) * palette.length)
  return palette[Math.min(palette.length - 1, index)]
}
