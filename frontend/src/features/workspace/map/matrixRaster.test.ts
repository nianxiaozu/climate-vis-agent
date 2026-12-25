import { describe, expect, it } from 'vitest'

import { createColorScale } from './colorScale'
import { rasterizeMatrix } from './matrixRaster'

describe('rasterizeMatrix', () => {
  it('keeps narrow peaks, original sample indices, and missing cells', () => {
    const image = { width: 2, height: 2, data: new Uint8ClampedArray(16) } as ImageData
    const raster = rasterizeMatrix([
      [1, 20, 0, 0],
      [null, null, -8, 1],
    ], image, createColorScale({ min: 0, max: 4 }, 'Viridis', 2))

    expect(Array.from(raster.samples)).toEqual([-1, 6, 1, 2])
    expect([image.data[3], image.data[7], image.data[11], image.data[15]]).toEqual([0, 255, 255, 255])
    expect(Array.from(image.data.slice(4, 7))).toEqual([68, 1, 84])
    expect(Array.from(image.data.slice(8, 11))).toEqual([253, 231, 37])
  })
})
