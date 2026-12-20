'use client'

import { useEffect, useState } from 'react'
import Link from 'next/link'
import { ArrowRight, FileSearch, Play, CheckCircle2, AlertTriangle } from 'lucide-react'
import { PageHeader, Panel, RiskBadge } from '@/components/dashboard/ui'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Bars } from '@/components/charts'
import { cn } from '@/lib/utils'
import { isDemoMode } from '@/lib/demo-mode'
import { apiJson } from '@/lib/api'
import type { OptimizationPolicy } from '@/lib/ai-services'
import { getScenarios, getPersistedScenarios, evaluateRecommendations, getSelectedResourceUid } from '@/lib/api-services'
import type { ScenarioItem, PersistedScenario, ServiceResult } from '@/lib/api-services'

const rows: { key: string; label: string; render: (s: ScenarioItem) => React.ReactNode }[] = [
  { key: 'capacity', label: 'Capacity', render: (s) => s.capacity },
  { key: 'cost', label: 'Estimated cost', render: (s) => `$${s.cost}` },
  { key: 'savings', label: 'Savings', render: (s) => (s.savings ? `${s.savings}%` : '—') },
  { key: 'cpu', label: 'CPU expected', render: (s) => `${s.cpuP99}% p99` },
  { key: 'latency', label: 'Latency', render: (s) => s.latency },
  { key: 'risk', label: 'Risk', render: (s) => (s.risk === 'None' ? '—' : <RiskBadge risk={s.risk} />) },
  {
    key: 'sla',
    label: 'SLA',
    render: (s) => (
      <Badge variant={s.sla === 'Pass' ? 'success' : s.sla === 'Warning' ? 'warning' : 'danger'}>
        {s.sla}
      </Badge>
    ),
  },
  { key: 'confidence', label: 'Confidence', render: (s) => (s.confidence ? `${s.confidence}%` : '—') },
]

export default function ScenariosPage() {
  const [scenarios, setScenarios] = useState<ScenarioItem[]>([])
  const [selected, setSelected] = useState('a')
  const [resourceUid, setResourceUid] = useState<string | null>(null)
  const [simulating, setSimulating] = useState(false)
  const [policies, setPolicies] = useState<OptimizationPolicy[]>([])
  const [policyUid, setPolicyUid] = useState('')
  const [simulateResult, setSimulateResult] = useState<string | null>(null)
  const [scenariosSource, setScenariosSource] = useState<'mock' | 'backend' | null>(null)
  const [scenariosStatus, setScenariosStatus] = useState<'loading' | 'ready' | 'empty' | 'error'>('loading')
  const [demoMode, setDemoModeState] = useState<boolean | null>(null)
  const [realResult, setRealResult] = useState<ServiceResult<PersistedScenario[]>>({ data: null, source: null, status: 'loading', error: null })

  useEffect(() => {
    const uid = getSelectedResourceUid()
    setResourceUid(uid)
    setDemoModeState(isDemoMode())
  }, [])

  useEffect(() => {
    if (demoMode === null) return
    if (demoMode) {
      getScenarios().then((res) => {
        setScenarios(res.data ?? [])
        setScenariosStatus(res.status)
        setScenariosSource(res.source)
      }).catch(() => setScenariosStatus('error'))
      return
    }
    if (!resourceUid) {
      setRealResult({ data: null, source: null, status: 'empty', error: 'no_resource' })
      return
    }
    getPersistedScenarios(resourceUid).then(setRealResult).catch(console.error)
    apiJson<{ items: OptimizationPolicy[] }>('/api/v1/recommendations/policies?enabled_only=true')
      .then(({ items }) => setPolicies(items.filter(policy => policy.enabled)))
      .catch(error => setSimulateResult(error.message))
  }, [demoMode, resourceUid])

  async function handleSimulate() {
    if (!resourceUid || !policyUid || demoMode !== false) return
    setSimulating(true)
    setSimulateResult(null)
    try {
      const result = await evaluateRecommendations(
        resourceUid,
        policyUid,
        30,
        '',
        '',
        'USD'
      )
      if (result.data) {
        setSimulateResult(`${result.data.state} · ${result.data.candidates.length} candidates · ${result.data.evidence_count} evidence items`)
      } else {
        setSimulateResult(result.error || 'Evaluation failed')
      }
    } catch {
      setSimulateResult('Evaluation failed')
    } finally {
      setSimulating(false)
    }
  }

  if (demoMode !== true) {
    return (
      <div>
        <PageHeader title="Scenario analysis" description="Persisted candidates and simulations for the selected resource. Missing values are never inferred." />
        {resourceUid && (
          <Panel title="Evaluate without saving" className="mb-4">
            <div className="flex flex-wrap items-center gap-3">
              <select aria-label="Enabled policy" className="rounded-md border bg-background p-2 text-sm"
                disabled={simulating} value={policyUid} onChange={e => { setPolicyUid(e.target.value); setSimulateResult(null) }}>
                <option value="">Select an enabled policy</option>
                {policies.map(p => <option key={p.policy_uid} value={p.policy_uid}>{p.name} · v{p.version}</option>)}
              </select>
              <Button size="sm" onClick={handleSimulate} disabled={!policyUid || simulating}>
                <Play /> {simulating ? 'Evaluating...' : 'Evaluate'}
              </Button>
              <Link className="text-sm underline" href="/dashboard/intelligence">Manage policies</Link>
            </div>
            {simulateResult && <p role="status" className="mt-3 text-sm">{simulateResult}</p>}
          </Panel>
        )}
        {realResult.status !== 'ready' || !realResult.data?.length ? (
          <Panel>
            <p className="text-sm text-muted-foreground">
              {realResult.status === 'loading' ? 'Loading scenarios...' : realResult.status === 'error' ?
                `Could not retrieve scenarios: ${realResult.error ?? 'Unknown error'}` :
                realResult.error === 'no_resource' ? 'Select a resource.' : 'No persisted scenarios for this resource.'}
            </p>
            <Button className="mt-3" size="sm" variant="outline" nativeButton={false} render={<Link href="/dashboard/intelligence" />}>Open recommendation evaluation</Button>
          </Panel>
        ) : realResult.data.map(scenario => (
          <Panel key={scenario.scenario_uid} className="mb-4" title={`Scenario ${scenario.scenario_uid.slice(0, 8)}`} description={`Status: ${scenario.status} · Horizon: ${scenario.horizon_days} days · Created: ${scenario.created_at}`}>
            {scenario.candidates.length === 0 ? <p className="text-xs text-muted-foreground">No persisted candidates.</p> : (
              <div className="overflow-x-auto">
                <table className="w-full min-w-[700px] text-sm">
                  <thead><tr className="border-b text-left text-xs text-muted-foreground">
                    <th className="p-2">Candidate</th><th className="p-2">Capacity</th><th className="p-2">Monthly cost</th>
                    <th className="p-2">Predicted CPU p99</th><th className="p-2">Latency p95</th><th className="p-2">Savings</th><th className="p-2">Feasible</th>
                  </tr></thead>
                  <tbody>{scenario.candidates.map(candidate => (
                    <tr key={candidate.candidate_id} className="border-b">
                      <td className="p-2">{candidate.candidate_id}{candidate.recommended ? ' · recommended' : ''}</td>
                      <td className="p-2">{candidate.capacity_vcores == null ? '—' : `${candidate.capacity_vcores} vCores`}{candidate.compute_model ? ` · ${candidate.compute_model}` : ''}</td>
                      <td className="p-2">{candidate.predicted_monthly_cost != null ? `$${candidate.predicted_monthly_cost.toFixed(2)} (simulated)` :
                        candidate.estimated_monthly_cost != null ? `$${candidate.estimated_monthly_cost.toFixed(2)} (candidate)` : '—'}</td>
                      <td className="p-2">{candidate.predicted_cpu_p99 == null ? '—' : `${candidate.predicted_cpu_p99}%`}</td>
                      <td className="p-2">{candidate.predicted_latency_p95_ms == null ? '—' : `${candidate.predicted_latency_p95_ms} ms`}</td>
                      <td className="p-2">{candidate.estimated_savings_pct == null ? '—' : `${candidate.estimated_savings_pct}%`}</td>
                      <td className="p-2">{candidate.feasible == null ? 'Not evaluated' : candidate.feasible ? 'Yes' : 'No'}</td>
                    </tr>
                  ))}</tbody>
                </table>
              </div>
            )}
          </Panel>
        ))}
      </div>
    )
  }

  if (scenariosStatus !== 'ready' || !scenarios.length) {
    return (
      <div>
        <PageHeader title="Scenario analysis" description="Comparison of evaluated configurations for the selected resource." />
        <Panel>
          <p className="text-sm text-muted-foreground">
            {scenariosStatus === 'loading' ? 'Loading scenarios...' : scenariosStatus === 'error'
              ? 'Could not retrieve scenarios.' : 'No evaluated scenarios available. The backend does not expose a scenario query for this view.'}
          </p>
        </Panel>
      </div>
    )
  }

  return (
    <div>
      <PageHeader
        title="Scenario analysis"
        description="Compare alternative Azure SQL configurations and their estimated cost, performance, and risk before deciding. Infeasible candidates are never promoted to a recommendation."
      />

      <Panel bodyClassName="p-0" className="overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full min-w-[640px] text-sm">
            <thead>
              <tr className="border-b border-border">
                <th className="px-5 py-3 text-left text-xs font-medium text-muted-foreground">Metric</th>
                {scenarios.map((s) => (
                  <th key={s.id} className="px-5 py-3 text-left">
                    <button
                      onClick={() => s.id !== 'current' && setSelected(s.id)}
                      className={cn(
                        'flex flex-col items-start gap-1 rounded-md px-2 py-1.5 text-left transition-colors',
                        s.id !== 'current' && 'hover:bg-muted',
                        selected === s.id && s.id !== 'current' && 'bg-primary/10',
                      )}
                    >
                      <span className="flex items-center gap-1.5 text-sm font-semibold text-foreground">
                        {s.label}
                        {s.recommended && <CheckCircle2 className="size-3.5 text-success" />}
                        {s.id === 'b' && <AlertTriangle className="size-3.5 text-warning" />}
                      </span>
                      <span className="text-xs font-normal text-muted-foreground">{s.capacity}</span>
                    </button>
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => (
                <tr key={row.key} className="border-b border-border last:border-0">
                  <td className="px-5 py-3 text-xs font-medium text-muted-foreground">{row.label}</td>
                  {scenarios.map((s) => (
                    <td
                      key={s.id}
                      className={cn(
                        'px-5 py-3 text-sm tabular-nums text-foreground',
                        selected === s.id && s.id !== 'current' && 'bg-primary/[0.04]',
                        s.id === 'b' && (row.key === 'sla' || row.key === 'cpu') && 'font-medium',
                      )}
                    >
                      {row.render(s)}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Panel>

      <div className="mt-4 grid gap-4 lg:grid-cols-3">
        <Panel title="Estimated monthly cost" description="Lower is cheaper — but not always feasible" className="lg:col-span-2" action={<Badge variant="outline" className="text-[9px]">{scenariosSource ?? 'Loading'}</Badge>}>
          <Bars
            data={scenarios.map((s) => ({ label: s.label, cost: s.cost }))}
            xKey="label"
            prefix="$"
            height={230}
            bars={[{ key: 'cost', color: 'var(--chart-1)', name: 'Est. cost' }]}
          />
        </Panel>

        <Panel title="Selected scenario" action={<Badge variant="outline" className="text-[9px]">{scenariosSource ?? 'Loading'}</Badge>}>
          {(() => {
            const s = scenarios.find((x) => x.id === selected) ?? scenarios[0]
            return (
              <div className="space-y-4">
                <div className="flex items-center justify-between">
                  <div>
                    <p className="text-sm font-semibold text-foreground">{s.label}</p>
                    <p className="text-xs text-muted-foreground">{s.capacity}</p>
                  </div>
                  {s.recommended ? (
                    <Badge variant="success">Recommended</Badge>
                  ) : (
                    <Badge variant="warning">Higher risk</Badge>
                  )}
                </div>
                <dl className="space-y-2 text-xs">
                  <Row label="Estimated cost" value={`$${s.cost} / mo`} />
                  <Row label="Savings" value={s.savings ? `${s.savings}%` : '—'} />
                  <Row label="CPU p99 (projected)" value={`${s.cpuP99}%`} />
                  <Row label="Latency impact" value={s.latency} />
                  <Row label="Confidence" value={s.confidence ? `${s.confidence}%` : '—'} />
                </dl>
                {s.id === 'b' && (
                  <div className="flex items-start gap-2 rounded-lg bg-warning/10 p-3 text-xs text-warning">
                    <AlertTriangle className="mt-px size-3.5 shrink-0" />
                    Projected p99 of 81% pushes SLA to Warning. Weaker feasibility — not recommended
                    despite larger nominal savings.
                  </div>
                )}
                <div className="flex flex-col gap-2">
                  <Button size="sm" nativeButton={false} render={<Link href="/dashboard/recommendations" />}>
                    Review recommendation
                    <ArrowRight />
                  </Button>
                  <div className="grid gap-2">
                    <Button size="sm" variant="outline" nativeButton={false} render={<Link href="/dashboard/recommendations" />}>
                      <FileSearch />
                      Evidence
                    </Button>
                  </div>
                </div>
              </div>
            )
          })()}
        </Panel>
      </div>

      {!resourceUid && (
        <div className="mt-4 rounded-lg border border-border bg-muted/50 p-6 text-center">
          <p className="text-sm text-muted-foreground">No resource selected</p>
          <p className="text-xs text-muted-foreground">
            Select a cloud resource from the top bar to enable scenario simulation.
          </p>
        </div>
      )}
    </div>
  )
}

function Row({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex items-center justify-between">
      <dt className="text-muted-foreground">{label}</dt>
      <dd className="font-medium tabular-nums text-foreground">{value}</dd>
    </div>
  )
}

const scenariosMock: ScenarioItem[] = [
  {
    id: 'current',
    label: 'Current',
    capacity: '8 vCores',
    vCores: 8,
    cost: 486,
    savings: null,
    cpuP99: 41,
    latency: 'baseline',
    latencyPct: 0,
    risk: 'None',
    sla: 'Pass',
    confidence: null,
    feasible: true,
    recommended: false,
  },
  {
    id: 'a',
    label: 'Candidate A',
    capacity: '4 vCores',
    vCores: 4,
    cost: 368,
    savings: 24.2,
    cpuP99: 58,
    latency: '+2.1%',
    latencyPct: 2.1,
    risk: 'Low',
    sla: 'Pass',
    confidence: 91,
    feasible: true,
    recommended: true,
  },
  {
    id: 'b',
    label: 'Candidate B',
    capacity: '2 vCores',
    vCores: 2,
    cost: 276,
    savings: 43.2,
    cpuP99: 81,
    latency: '+9.7%',
    latencyPct: 9.7,
    risk: 'Medium',
    sla: 'Warning',
    confidence: 74,
    feasible: true,
    recommended: false,
  },
]
