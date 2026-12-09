import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { SystemStatus } from './SystemStatus'

function renderWithClient() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={qc}>
      <SystemStatus />
    </QueryClientProvider>,
  )
}

describe('SystemStatus', () => {
  afterEach(() => vi.unstubAllGlobals())

  it('shows ready when backend reports ready', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify({ status: 'ready', checks: { database: { connected: true } } }))))
    renderWithClient()
    expect(await screen.findByText('Backend ready')).toBeInTheDocument()
  })

  it('shows unavailable when database is down', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify({ status: 'unavailable', checks: { database: { connected: false } } }), { status: 503 })))
    renderWithClient()
    expect(await screen.findByText('Database unavailable')).toBeInTheDocument()
  })

  it('shows unreachable on network error', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => { throw new TypeError('network') }))
    renderWithClient()
    expect(await screen.findByText('Backend unreachable')).toBeInTheDocument()
  })
})
