import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { FeatureStatusTag } from './FeatureStatusTag'

describe('FeatureStatusTag', () => {
  it.each([
    ['active', '可用'],
    ['planned', '计划中'],
    ['in_progress', '开发中'],
    ['disabled', '暂不可用'],
  ] as const)('renders the %s status distinctly', (status, label) => {
    render(<FeatureStatusTag status={status} />)

    const tag = screen.getByText(label)
    expect(tag).toBeInTheDocument()
    expect(tag).toHaveAttribute('data-status', status)
  })

  it('can hide the active state when only unavailable states matter', () => {
    const { container } = render(
      <FeatureStatusTag status="active" hideWhenActive />,
    )
    expect(container).toBeEmptyDOMElement()
  })
})
