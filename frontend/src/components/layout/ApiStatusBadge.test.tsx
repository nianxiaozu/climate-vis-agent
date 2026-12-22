import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const mocks = vi.hoisted(() => ({
  getApiHealth: vi.fn(),
}))

vi.mock('../../api/client', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../api/client')>()
  return { ...actual, ...mocks }
})

import { ApiError } from '../../api/client'
import { ApiStatusBadge } from './ApiStatusBadge'

beforeEach(() => {
  mocks.getApiHealth.mockReset()
})

describe('ApiStatusBadge', () => {
  it('shows online after a successful real health check and can retry', async () => {
    const user = userEvent.setup()
    mocks.getApiHealth.mockResolvedValue({ status: 'ok' })
    render(<ApiStatusBadge />)

    expect(screen.getByText('API 检查中')).toBeInTheDocument()
    expect(await screen.findByText('API 在线')).toBeInTheDocument()

    await user.click(
      screen.getByRole('button', { name: /API 在线，点击重新检查/ }),
    )
    await waitFor(() => expect(mocks.getApiHealth).toHaveBeenCalledTimes(2))
  })

  it('shows offline when the backend cannot be reached', async () => {
    mocks.getApiHealth.mockRejectedValue(
      new ApiError('无法连接后端服务。', {
        status: 0,
        code: 'NETWORK_ERROR',
      }),
    )
    render(<ApiStatusBadge />)

    expect(await screen.findByText('API 离线')).toBeInTheDocument()
    expect(
      screen.getByRole('button', { name: /API 离线，点击重新检查/ }),
    ).toBeInTheDocument()
  })
})
