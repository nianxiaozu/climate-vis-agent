/**
 * Return the number of leading groups that fit before the overflow trigger.
 * When every group fits, no overflow trigger is rendered.
 */
export function computeVisibleGroupCount(
  groupWidths: readonly number[],
  availableWidth: number,
  gap: number,
  moreWidth: number,
): number {
  const count = groupWidths.length
  if (count === 0) {
    return 0
  }
  if (availableWidth <= 0) {
    return 0
  }

  const widthOf = (visibleCount: number): number =>
    groupWidths
      .slice(0, visibleCount)
      .reduce((total, width) => total + width, 0) +
    gap * Math.max(0, visibleCount - 1)

  if (widthOf(count) <= availableWidth) {
    return count
  }

  for (let visibleCount = count - 1; visibleCount >= 1; visibleCount -= 1) {
    if (widthOf(visibleCount) + gap + moreWidth <= availableWidth) {
      return visibleCount
    }
  }
  return 0
}
