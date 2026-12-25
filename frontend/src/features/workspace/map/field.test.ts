import { describe, expect, it } from 'vitest'
import { createColorScale } from './colorScale'
import { paintBands, pick, prepareField, ticks } from './field'

describe('geographic field', () => {
  it('keeps the angular aspect ratio and source indices on descending axes', () => {
    const grid = prepareField({
      lon: [110, 100], lat: [20, 15],
      values: [[1, 2], [null, 4.2e-9]],
    })!
    expect(grid.ratio).toBe(2)
    expect(pick(grid, 0.2, 0.8)).toEqual({ lon: 100, lat: 15, value: 4.2e-9 })
    expect(pick(grid, 0.85, 0.85).value).toBeNull()
    expect(pick(grid, 0.85, 0.2).value).toBe(1)
  })

  it('fills interpolated bands and leaves masked cells transparent', () => {
    const grid = prepareField({
      lon: [100, 110], lat: [10, 20],
      values: [[1, null], [3, 4]],
    })!
    const image = { data: new Uint8ClampedArray(40), width: 5, height: 2 } as ImageData
    paintBands(grid, image, createColorScale(grid, 'Viridis', 16))
    expect(image.data.slice(0, 4)).not.toEqual(image.data.slice(8, 12))
    expect(image.data.slice(8, 12)).not.toEqual(image.data.slice(16, 20))
    expect(image.data[19]).toBe(255)
    expect(image.data[39]).toBe(0)
  })

  it('supports both global longitude conventions and computes readable ticks', () => {
    for (const start of [-180, 0]) {
      const lon = Array.from({ length: 360 }, (_, i) => start + i + 0.5)
      const lat = Array.from({ length: 180 }, (_, i) => 89.5 - i)
      const grid = prepareField({ lon, lat, values: lat.map(() => lon) })!
      expect(grid.ratio).toBe(2)
      expect(grid.x.min).toBe(start)
      expect(grid.x.max).toBe(start + 360)
      expect(ticks(grid.x, 500, 76).map((t) => t.percent)).toContain(50)
      expect(ticks(grid.x, 226, 76).map((t) => t.percent)).toEqual([0, 50, 100])
    }
  })

  it('handles single points, constant fields and empty values', () => {
    const point = { lon: [105], lat: [45] }
    const grid = prepareField({ ...point, values: [[0]] })!
    expect(pick(grid, 0, 0).value).toBe(0)
    expect(prepareField({ ...point, values: [[null]] })).toBeNull()
  })
})
