import { describe, expect, it } from 'vitest'

import { computeVisibleGroupCount } from './overflow'

describe('Toolbar overflow calculation', () => {
  it('keeps every group when they all fit', () => {
    expect(computeVisibleGroupCount([50, 60, 70], 200, 2, 40)).toBe(3)
  })

  it('keeps the widest prefix that leaves room for the overflow trigger', () => {
    expect(computeVisibleGroupCount([60, 60, 60, 60], 190, 2, 50)).toBe(2)
  })

  it('returns zero when even the overflow trigger is too wide', () => {
    expect(computeVisibleGroupCount([60, 60], 100, 2, 50)).toBe(0)
  })

  it('handles empty groups and unavailable width', () => {
    expect(computeVisibleGroupCount([], 500, 2, 40)).toBe(0)
    expect(computeVisibleGroupCount([60, 60], 0, 2, 40)).toBe(0)
  })
})
