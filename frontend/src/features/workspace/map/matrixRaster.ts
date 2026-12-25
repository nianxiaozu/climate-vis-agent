import { bandColor, type ColorScale } from './colorScale'

/** 将每个绘图像素对应的样本压缩为绝对值最大的原始格点，保留窄峰。 */
export function rasterizeMatrix(
  values: (number | null)[][],
  image: ImageData,
  scale: ColorScale,
) {
  const { width, height, data } = image
  const columns = values[0].length
  const rows = values.length
  const samples = new Int32Array(width * height).fill(-1)

  for (let y = 0; y < rows; y++) {
    const pixelRow = (height - 1 - Math.floor(y * height / rows)) * width
    for (let x = 0; x < columns; x++) {
      const value = values[y][x]
      if (value === null) continue
      const pixel = pixelRow + Math.floor(x * width / columns)
      const current = samples[pixel]
      if (current === -1 || Math.abs(value) > Math.abs(values[Math.floor(current / columns)][current % columns]!)) {
        samples[pixel] = y * columns + x
      }
    }
  }

  samples.forEach((sample, pixel) => {
    if (sample === -1) return
    const value = values[Math.floor(sample / columns)][sample % columns]!
    const color = bandColor(value, scale)
    const offset = pixel * 4
    data[offset] = color >> 16
    data[offset + 1] = (color >> 8) & 255
    data[offset + 2] = color & 255
    data[offset + 3] = 255
  })

  return { samples, width, height }
}
