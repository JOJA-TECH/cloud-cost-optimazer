import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { AuthProvider } from '@/components/auth-provider'
import { AuthGuard } from '@/components/auth-guard'
import { DashboardShell } from '@/components/dashboard/shell'
import Login from '@/app/login/page'
import Home from '@/app/page'
import Register from '@/app/register/page'
import Callback from '@/app/auth/oidc/callback/page'
import Overview from '@/app/dashboard/page'
import Costs from '@/app/dashboard/costs/page'
import Performance from '@/app/dashboard/performance/page'
import Configuration from '@/app/dashboard/configuration/page'
import Diagnostics from '@/app/dashboard/diagnostics/page'
import Forecasting from '@/app/dashboard/forecasting/page'
import History from '@/app/dashboard/history/page'
import Intelligence from '@/app/dashboard/intelligence/page'
import Recommendations from '@/app/dashboard/recommendations/page'
import Reports from '@/app/dashboard/reports/page'
import Scenarios from '@/app/dashboard/scenarios/page'
import Workload from '@/app/dashboard/workload/page'
import { setDemoMode } from '@/lib/demo-mode'
import { getSelectedResourceUid, getTimeRange, setSelectedResourceUid, setTimeRange } from '@/lib/api-services'
import * as auth from '@/lib/auth'
import { apiJson, apiError, apiFetch } from '@/lib/api'

const router = vi.hoisted(() => ({ push: vi.fn(), replace: vi.fn(), refresh: vi.fn() }))
vi.mock('next/navigation', () => ({ useRouter: () => router, usePathname: () => '/dashboard' }))
const request = vi.fn<typeof fetch>()
const session = {
  email: 'test@example.org', display_name: 'Tester', access_token: 'session', refresh_token: 'refresh',
  expires_at: Date.now() + 600000, user_id: 'user', org_id: 'org', org_role: 'viewer',
}
beforeEach(() => {
  vi.clearAllMocks()
  sessionStorage.clear()
  vi.stubGlobal('fetch', request.mockReset().mockImplementation(async () => Response.json([])))
  vi.stubGlobal('ResizeObserver', class {
    observe() {}
    unobserve() {}
    disconnect() {}
  })
})
afterEach(cleanup)

it('compares simulated and catalog prices and evaluates without saving', async () => {
  setSelectedResourceUid('db')
  setTimeRange('2026-01-01T00:00:00Z', '2026-01-02T00:00:00Z')
  const policy_uid = '50225709-1486-4b13-a53a-a85c7212b864'
  const candidates = [
    { candidate_id: 1, recommended: true, predicted_monthly_cost: 10, estimated_monthly_cost: 15,
      capacity_vcores: 2, compute_model: 'serverless', predicted_cpu_p99: 50, predicted_latency_p95_ms: 4,
      estimated_savings_pct: 20, feasible: true },
    { candidate_id: 2, estimated_monthly_cost: 25, feasible: false },
    { candidate_id: 3 },
  ]
  request.mockResolvedValueOnce(Response.json([{ scenario_uid: 'test', candidates }, { scenario_uid: 'empty', candidates: [] }]))
    .mockResolvedValueOnce(Response.json({ items: [{ policy_uid, enabled: true, name: 'Safe', version: 1 }] }))
    .mockResolvedValueOnce(Response.json({ state: 'complete', candidates, evidence_count: 9 }))
  render(<Scenarios />)
  await screen.findByText(/Safe · v1/)
  for (const text of ['$10.00 (simulated)', '$25.00 (candidate)', 'Not evaluated', 'No persisted candidates.']) {
    expect(screen.getByText(text)).toBeTruthy()
  }
  fireEvent.change(screen.getByLabelText('Enabled policy'), { target: { value: policy_uid } })
  fireEvent.click(screen.getByText('Evaluate'))
  expect(await screen.findByText('complete · 3 candidates · 9 evidence items')).toBeTruthy()
  expect(request.mock.lastCall?.[0]).toMatch(/recommendations\/evaluate$/)
})

function withCloudResources() {
  request.mockResolvedValueOnce(Response.json([{ cloud_account_id: 'account', display_name: 'QA' }]))
    .mockResolvedValueOnce(Response.json(['primary', 'backup'].map(database_name => ({
      resource_uid: database_name, database_name, server_name: 'sql', region_code: 'eastus',
    }))))
}

it('switches databases and updates the dashboard window', async () => {
  auth.restoreSession(session)
  withCloudResources()
  request.mockImplementation(async () => Response.json([{ capacity_vcores: 4, max_size_bytes: 2 ** 30 }]))
  const { container } = render(<AuthProvider><DashboardShell>Live dashboard</DashboardShell></AuthProvider>)
  await screen.findByText('Live dashboard')
  expect(getSelectedResourceUid()).toBe('primary')
  fireEvent.click(screen.getByLabelText('Select database'))
  expect(screen.getByLabelText('Select database').getAttribute('aria-expanded')).toBe('true')
  fireEvent.click(await screen.findByText('backup'))
  expect(getSelectedResourceUid()).toBe('backup')
  const dates = container.querySelectorAll('input[type="datetime-local"]')
  for (const [i, value] of ['2026-01-01T10:00', '2026-01-02T10:00'].entries()) {
    fireEvent.change(dates[i], { target: { value } })
    expect(getTimeRange()?.[i === 0 ? 'from' : 'to']).toBe(new Date(value).toISOString())
  }
  fireEvent.click(screen.getByLabelText('Open menu'))
  fireEvent.click(screen.getByLabelText('Dismiss navigation'))
  expect(screen.queryByLabelText('Dismiss navigation')).toBeNull()
})

it('calculates evidence and retrieves the persisted recommendation after policy creation', async () => {
  withCloudResources()
  const policy = { policy_uid: 'policy', name: 'Conservative', version: 1, enabled: true }
  let generated = false
  request.mockImplementation(async (input, init) => {
    const path = new URL(String(input)).pathname.split('/').pop()
    switch (path) {
      case 'snapshots': return Response.json([{ cpu_avg: 34, cpu_max: 50, computed_at: '2026-02-01' }])
      case 'percentiles': return Response.json([{ percentile: 95, value: 41 }, { percentile: 99, value: 48 }])
      case 'trends': return Response.json([{ metric_code: 'cpu', slope: 2 }])
      case 'forecasts': return Response.json([{ target_metric: 'cpu', step_unit: '1h', y_pred: 34, y_lower: 20, y_upper: 50 }])
      case 'patterns': return Response.json({ intensity_band: 'stable' })
      case 'capacity': return Response.json({ headroom_pct: 20, peak_utilization: 80 })
      case 'costs': return Response.json({ available: true, currency: 'USD', actual_monthly_cost: 90, projected_monthly: 70 })
      case 'des': return Response.json({ capacity_e: 0.9, cost_e: 0.8, performance_e: 0.6 })
      case 'policies': return Response.json(init?.method === 'POST' ? policy : { items: [] })
      case 'recommendation':
        generated = true
        return Response.json({ id: 'job', status: 'completed' })
      case 'recommendations': return Response.json({ items: generated ? [{
        recommendation_uid: 'rec', action: { type: 'resize' }, generation_state: 'complete',
        current_configuration: { SKUName: 'large' }, proposed_configuration: { sku_name: 'small' },
        risk: { level: 'low' }, confidence: { score: 0.91 }, rationale: { summary: 'Underutilized', factors: ['Low CPU'] },
        estimated_saving: { monthly_amount: 20, currency: 'USD' },
      }] : [] })
      default: throw new Error(`Unexpected endpoint ${path}`)
    }
  })
  render(<Intelligence />)
  await screen.findByText('stable')
  fireEvent.click(screen.getByText('Calculate evidence'))
  await screen.findByText('Calculate evidence')
  fireEvent.change(screen.getByPlaceholderText(/conservative/), { target: { value: policy.name } })
  for (const input of screen.getAllByPlaceholderText('Optional')) fireEvent.change(input, { target: { value: '0.7' } })
  fireEvent.click(screen.getByText('Save policy to backend'))
  await screen.findByText(/Conservative · v1/)
  fireEvent.click(screen.getByText('Generate recommendation'))
  expect(await screen.findByText('large → small')).toBeTruthy()
  expect(screen.getByText('Low CPU')).toBeTruthy()
  const submission = request.mock.calls.find(([url]) => String(url).endsWith('/jobs/recommendation'))
  expect(JSON.parse(String(submission?.[1]?.body))).toMatchObject({ resource_uid: 'primary', policy_uid: 'policy' })
})

it('opens the mobile menu and offers a dashboard link', () => {
  render(<Home />)
  fireEvent.click(screen.getByLabelText('Open menu'))
  expect(screen.getByLabelText('Close menu').getAttribute('aria-expanded')).toBe('true')
  expect(screen.getAllByText('Dashboard').some(el => el.getAttribute('href') === '/dashboard')).toBe(true)
  fireEvent.click(screen.getByLabelText('Close menu'))
  expect(screen.getByLabelText('Open menu').getAttribute('aria-expanded')).toBe('false')
})

it('generates, queues, refreshes and cancels reports in the selected project', async () => {
  setSelectedResourceUid('db')
  const created_at = '2026-01-01T00:00:00Z'
  setTimeRange(created_at, '2026-01-02T00:00:00Z')
  const job = { job_uid: 'queued-job', created_at, status: 'queued' }
  request.mockResolvedValueOnce(Response.json([{ data_resource_uid: 'db', project_id: 'p' }]))
    .mockResolvedValueOnce(Response.json({
      report: { uid: 'report', status: 'completed', format: 'json', created_at },
      artifact: { uid: 'a', storage_uri: 'stored' },
    }))
    .mockResolvedValueOnce(Response.json(job))
    .mockResolvedValueOnce(Response.json({ ...job, status: 'running' }))
    .mockResolvedValueOnce(Response.json({ ...job, status: 'cancelled' }))
  render(<Reports />)
  await waitFor(() => expect(auth.getProjectId()).toBe('p'))
  fireEvent.change(screen.getByPlaceholderText(/Q3 2026/), { target: { value: 'Test report' } })
  for (const checkbox of screen.getAllByRole('checkbox')) fireEvent.click(checkbox)
  for (const [label, status] of [[/Generate report \(/, 'completed'], [/Queue report as/, 'queued'],
    [/Refresh statuses/, 'running'], [/Cancel job/, 'cancelled']] as const) {
    fireEvent.click(screen.getByRole('button', { name: label }))
    expect(await screen.findByText(new RegExp(`^${status}$`, 'i'), { selector: 'tbody *' })).toBeTruthy()
  }
  expect(JSON.parse(String(request.mock.calls[1][1]?.body))).toMatchObject({ title: 'Test report', resource_uid: 'db' })
})

const pages = [
  ['Overview', Overview], ['Costs', Costs], ['Performance', Performance],
  ['Configuration', Configuration], ['Diagnostics', Diagnostics], ['Forecasting', Forecasting],
  ['History', History], ['AI and analytics', Intelligence], ['Recommendation detail', Recommendations],
  ['Reports', Reports], ['Scenario analysis', Scenarios], ['Workload analysis', Workload],
] as const

for (const mode of ['demo', 'empty', 'offline']) {
  it.each(pages)(`${mode}: %s remains usable without a live backend`, async (title, Page) => {
    if (mode !== 'empty') {
      setSelectedResourceUid('demo-resource')
      setTimeRange('2026-01-01T00:00:00Z', '2026-02-01T00:00:00Z')
    }
    if (mode === 'demo') setDemoMode(true)
    if (mode === 'offline') request.mockRejectedValue(new Error('offline'))
    await act(async () => { render(<AuthProvider><Page /></AuthProvider>) })
    expect(screen.getByRole('heading', { name: title, level: 1 })).toBeTruthy()
    if (mode === 'demo') expect(request).not.toHaveBeenCalled()
  })
}

it('registers an account then retries an unsuccessful login', async () => {
  const type = (label: string, value: string) => fireEvent.change(screen.getByLabelText(label), { target: { value } })
  const form = render(<Register />)
  type('Email', session.email)
  type('Display name', session.display_name)
  type('Password', 'local-test')
  fireEvent.click(screen.getByRole('button', { name: 'Sign up' }))
  await waitFor(() => expect(router.push).toHaveBeenCalledWith('/login'))
  form.unmount()
  request.mockResolvedValueOnce(Response.json({ message: 'Try again' }, { status: 401 }))
    .mockResolvedValueOnce(Response.json(session))
  render(<AuthProvider><Login /></AuthProvider>)
  type('Email', session.email)
  type('Password', 'local-test')
  fireEvent.click(screen.getByRole('button', { name: 'Sign in' }))
  expect(await screen.findByText('Try again')).toBeTruthy()
  fireEvent.click(screen.getByRole('button', { name: 'Sign in' }))
  await waitFor(() => expect(router.replace).toHaveBeenCalledWith('/dashboard'))
  expect(auth.getUserEmail()).toBe(session.email)
  expect(auth.isAuthenticated()).toBe(true)
})

it('restores an OIDC session and loads the scoped dashboard', async () => {
  request.mockResolvedValueOnce(Response.json(session))
  const view = render(<AuthProvider><Callback /></AuthProvider>)
  await waitFor(() => expect(router.replace).toHaveBeenCalledWith('/dashboard'))
  setDemoMode(true)
  view.rerender(<AuthProvider><AuthGuard><DashboardShell>Protected content</DashboardShell></AuthGuard></AuthProvider>)
  expect(await screen.findByText('Protected content')).toBeTruthy()
  expect(auth.getUserName()).toBe('Tester')
})

it('coalesces simultaneous session renewals and preserves project scope', async () => {
  auth.restoreSession({ ...session, expires_at: Date.now() })
  auth.setProjectId('p')
  request.mockResolvedValueOnce(Response.json({ ...session, access_token: 'renewed' }))
  await Promise.all([apiJson('/a'), apiJson('/b')])
  expect(request).toHaveBeenCalledTimes(3)
  for (const [, init] of request.mock.calls.slice(1)) {
    expect(init?.headers).toMatchObject({ Authorization: 'Bearer renewed', 'X-Project-ID': 'p' })
  }
  auth.setProjectId(null)
  request.mockResolvedValueOnce(new Response(null, { status: 401 }))
    .mockResolvedValueOnce(Response.json(session)).mockResolvedValueOnce(Response.json({ ok: true }))
  expect(await apiJson('/retry')).toEqual({ ok: true })
  expect(auth.getProjectId()).toBeNull()
})

it('identifies unavailable storage and prevents live queries in demo mode', async () => {
  const err = await apiError(Response.json({ code: 'DATA_STORAGE_UNAVAILABLE' }, { status: 503 }))
  expect(err.message).toMatch(/storage unavailable/)
  expect((await apiError(new Response('error', { status: 500 }))).message).toBe('Error 500')
  setDemoMode(true)
  await expect(apiFetch('/api/v1/jobs')).rejects.toThrow(/Demo mode/)
  expect(request).not.toHaveBeenCalled()
})
