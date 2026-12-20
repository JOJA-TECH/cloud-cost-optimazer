import { beforeEach, expect, it, vi } from 'vitest'
import * as data from '@/lib/api-services'
import * as ai from '@/lib/ai-services'
import { setDemoMode } from '@/lib/demo-mode'

const uid = 'db1'
const period = { from: '2026-01-01T00:00:00Z', to: '2026-01-03T00:00:00Z' }
const policy = 'bbbbbbbb-1111-2222-3333-444444444444'
const requests = vi.fn<typeof fetch>()
const select = () => {
  data.setSelectedResourceUid(uid)
  data.setTimeRange(period.from, period.to)
}
function respondWith(value: unknown) {
  requests.mockImplementation(async () => Response.json(value))
}

beforeEach(() => {
  sessionStorage.clear()
  requests.mockReset()
  vi.stubGlobal('fetch', requests)
})

it('restores the selected database and converts storage capacity into GiB', async () => {
  select()
  requests.mockResolvedValueOnce(Response.json([{ cloud_account_id: 'a' }]))
    .mockResolvedValueOnce(Response.json([{ resource_uid: 'db2' }, { resource_uid: uid, database_name: 'primary' }]))
    .mockResolvedValueOnce(Response.json([{ max_size_bytes: 2 ** 31, capacity_vcores: 4 }]))
  expect(await data.getDashboardResource()).toMatchObject({
    source: 'backend', data: { name: 'primary', storageLimitGb: 2, vCores: 4 },
  })
  respondWith([{ data_resource_uid: uid, project_id: 'p' }, { data_resource_uid: uid, project_id: 'p' }])
  expect((await data.getResourceProjects(uid)).data).toEqual(['p'])
  respondWith([])
  expect((await data.getDashboardResource()).error).toBe('no_resource')
  requests.mockRejectedValueOnce(new Error('offline'))
  expect((await data.getDashboardResource()).error).toBe('offline')
})

it('requires selection and a valid reporting window before requesting data', async () => {
  sessionStorage.setItem('cco_time_range', '{')
  expect(data.getTimeRange()).toBeNull()
  for (const load of [data.getMetrics, data.getCosts, data.getConfigSnapshots, data.getPercentiles,
    data.getTrends, data.getCapacityAnalysis, data.getDESComponents, data.getAnalyticsForecasts,
    data.computeSnapshots, data.getPerfSeries, data.getKpis, data.getWorkloadHourly, data.getWaitCategories,
    data.getTopQueries, data.getRecommendationSummary, data.getDataQuality]) {
    expect((await load()).status).toBe('empty')
  }
  data.setSelectedResourceUid(uid)
  for (const load of [data.getCosts, data.getPercentiles, data.getCapacityAnalysis, data.getTrends,
    data.getDESComponents, data.getAnalyticsForecasts, data.computeSnapshots, data.getPerfSeries]) {
    expect((await load()).error).toBe('time_range missing')
  }
  data.setSelectedResourceUid(null)
  expect(data.getSelectedResourceUid()).toBeNull()
  expect(requests).not.toHaveBeenCalled()
})

it('aggregates unsorted billing records and separates projections from actual costs', async () => {
  select()
  const costs = [
    { usage_date: '02', service_name: 'IO', pre_tax_cost: 5 },
    { usage_date: '01', service_name: 'SQL', pre_tax_cost: 3 },
    { usage_date: '01', service_name: 'SQL', pre_tax_cost: 4 },
  ]
  respondWith(costs)
  expect((await data.getCostDaily()).data?.map(d => [d.day, d.billed, d.cumulative])).toEqual([['01',7,7],['02',5,12]])
  expect((await data.getCostComponents()).data?.map(d => d.current)).toEqual([5,7])
  requests.mockResolvedValueOnce(Response.json(costs)).mockResolvedValueOnce(Response.json({ items: [] }))
    .mockResolvedValueOnce(Response.json({ available: true, projected_monthly: 75 }))
  expect((await data.getKpis()).data).toMatchObject({ currentCost: 12, estimatedCost: 75, estimatedSavings: null })
  respondWith([])
  for (const load of [data.getKpis, data.getCostDaily, data.getCostComponents]) {
    expect((await load()).status).toBe('empty')
  }
})

it('combines percentiles and measurements by timestamp, retaining zeroes', async () => {
  select()
  const values = [0.5, 0.95, 0.99, 0.1].map(percentile => ({ percentile, period_start_utc: period.from, value: 0 }))
  requests.mockImplementation(async url => Response.json(String(url).includes('percentiles') ? values : {
    points: [{ timestamp_utc: period.from, avg: 4.25 }, { timestamp_utc: period.to, avg: null }],
  }))
  expect((await data.getPerfSeries()).data).toMatchObject([{ p50: 0, p95: 0, p99: 0, io: 4.3, sessions: 4 }])
  expect((await data.getPerfSummary()).data).toHaveLength(3)
  requests.mockRejectedValueOnce(new Error('offline'))
  expect((await data.getPerfSeries()).error).toBe('offline')
})

it('distinguishes missing telemetry from measured zeros and rejects malformed samples', async () => {
  select()
  respondWith([0, 4].map(workload_intensity => ({ hour_of_day: 2, workload_intensity, available_metrics: ['workload_intensity'] })))
  expect((await data.getWorkloadHourly()).data).toMatchObject([{ hour: '02:00', intensity: 2, concurrency: null }])
  respondWith([{ hour_of_day: 25, available_metrics: [] }])
  expect((await data.getWorkloadHourly()).status).toBe('error')
  for (const value of [-1, 0, 2]) {
    respondWith([{ name: 'IO', total_wait_ms: value }])
    expect((await data.getWaitCategories()).status).toBe(value < 0 ? 'error' : value ? 'ready' : 'empty')
  }
  respondWith({ coverage_ratio: 0.8, gaps: 2, state: 'partial' })
  expect((await data.getDataQuality()).source).toBe('backend')
  respondWith({})
  expect((await data.getDataQuality()).status).toBe('error')
  expect((await data.getTopQueries()).status).toBe('error')
})

it('maps recommendation evidence, risk levels and approval actions', async () => {
  select()
  const item = { resource_uid: uid, recommendation_uid: 'id', risk: { level: 'critical' },
    current_configuration: { SKUName: 'a' }, proposed_configuration: { CapacityVCores: 2 },
    confidence: { score: 0.863 }, estimated_saving: { monthly_amount: 42, period_start: period.from, period_end: period.to } }
  respondWith({ items: [item] })
  expect((await data.getRecommendationSummary()).data).toMatchObject({ from: 'a', to: '2 vCores', risk: 'High', confidence: 86, savingsAbs: 42 })
  expect((await data.getHistory()).data).toHaveLength(1)
  respondWith(item)
  expect((await data.getRecommendation('id')).data?.id).toBe('id')
  expect((await data.getRecommendations()).status).toBe('error')
  for (const [name, action] of Object.entries({ accept: data.acceptRecommendation, apply: data.applyRecommendation,
    reject: data.rejectRecommendation, dismiss: data.dismissRecommendation })) {
    await action('id')
    expect(requests).toHaveBeenLastCalledWith(expect.stringContaining(`/id/${name}`), expect.objectContaining({ method: 'POST' }))
  }
  expect((await data.evaluateRecommendations(uid, 'bad', 30, period.from, period.to)).status).toBe('error')
  expect((await data.evaluateRecommendations(uid, policy, 30, period.from, period.to)).status).toBe('ready')
})

it('sends analytics computations with the appropriate time fields', async () => {
  select()
  respondWith({ computed: 1 })
  for (const run of [data.computeSnapshots, data.computePercentiles, data.computeTrends, data.detectPatterns,
    data.analyzeAnalyticsCosts, data.analyzeCapacity, data.computeDES, data.requestForecast]) {
    expect((await run()).status).toBe('ready')
  }
  const payloads = requests.mock.calls.map(([, init]) => JSON.parse(String(init?.body)))
  expect(payloads[0]).toEqual({ resource_uid: uid, ...period })
  expect(payloads[5]).toMatchObject({ period_start: period.from })
  expect(payloads[7]).toMatchObject({ horizon_steps: 1, step_unit: '1h' })
  expect(payloads[7]).not.toHaveProperty('from')
})

it('keeps partial analytical results and reports individual computation failures', async () => {
  respondWith([])
  requests.mockRejectedValueOnce(new Error('maintenance'))
  const workspace = await ai.loadAnalyticsWorkspace(uid, period)
  expect(workspace.errors).toEqual(['Snapshots: maintenance'])
  expect(workspace.snapshots).toEqual([])
  requests.mockRejectedValueOnce(new Error('offline'))
  expect(await ai.computeAnalytics(uid, period)).toEqual(['Snapshots horarios: offline'])
  respondWith({ id: 'job' })
  await ai.enqueueBackendRecommendation({ ...period, resource_uid: uid, policy_uid: policy, horizon_days: 7, currency: 'USD' })
  expect(JSON.parse(String(requests.mock.lastCall?.[1]?.body)).force_refresh).toBe(true)
  expect(await ai.getBackendJobStatus('job')).toMatchObject({ id: 'job' })
  expect(await ai.listBackendRecommendations()).toEqual([])
  await ai.decideBackendRecommendation('id', 'accept')
  expect(requests.mock.lastCall?.[0]).toMatch(/id\/accept$/)
})

it('validates report options and downloads only persisted artifacts', async () => {
  const params = { resource_uid: uid, ...period, format: 'html' as const }
  expect((await data.queueOptimizationReport({ ...params, include_audit: false, include_trace: true })).status).toBe('error')
  expect(requests).not.toHaveBeenCalled()
  respondWith({ job_uid: uid })
  expect((await data.generateOptimizationReport(params)).status).toBe('ready')
  expect((await data.queueOptimizationReport(params)).data?.job_uid).toBe(uid)
  expect((await data.getReportStatus(uid)).status).toBe('ready')
  expect((await data.cancelReport(uid)).status).toBe('ready')
  expect((await data.downloadReportArtifact(uid)).status).toBe('empty')
  requests.mockResolvedValueOnce(Response.json({ artifact: { storage_uri: 'stored' } })).mockResolvedValueOnce(new Response('report'))
  expect((await data.downloadReportArtifact(uid)).data?.size).toBe(6)
})

it('isolates demo data from backend mutations', async () => {
  setDemoMode(true)
  for (const load of [data.getDashboardResource, data.getKpis, data.getCostDaily, data.getCostComponents,
    data.getPerfSeries, data.getPerfSummary, data.getReliabilityEvents, data.getScenarios, data.getRecommendationSummary,
    data.getForecastSeries, data.getForecastMeta, data.getAnalyticsForecasts, data.getWorkloadHourly, data.getWorkloadPatterns,
    data.getWorkloadClassification, data.getTopQueries, data.getWaitCategories, data.getHistory, data.getDataQuality]) {
    expect((await load()).source).toBe('mock')
  }
  expect((await data.computeSnapshots()).status).toBe('error')
  expect(requests).not.toHaveBeenCalled()
  setDemoMode(false)
})
