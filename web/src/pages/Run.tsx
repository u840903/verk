import { useEffect, useMemo, useState } from 'react'
import { ArrowLeft, Bot, GitPullRequest, TriangleAlert } from 'lucide-react'
import { ActivityCard } from '@/components/ActivityCard'
import { AgentDetail } from '@/components/AgentDetail'
import { AgentList } from '@/components/AgentList'
import { ChecksCard } from '@/components/ChecksCard'
import { DecisionsCard } from '@/components/DecisionsCard'
import { PhaseStepper } from '@/components/PhaseStepper'
import { StallCallout } from '@/components/StallCallout'
import { StatusBadge } from '@/components/StatusBadge'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import type { RunDetail } from '@/lib/api'
import { ago, dateTime, prLabel, safeUrl } from '@/lib/format'
import { columnOfPhase, phaseOfColumn, phaseTitle } from '@/lib/phases'

function Meta({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <span className="inline-flex items-baseline gap-1.5">
      <span className="text-muted-foreground">{label}</span>
      <span className="text-foreground tabular-nums">{children}</span>
    </span>
  )
}

function currentStep(run: RunDetail): string {
  const cols = run.columns ?? []
  const cur = cols.find((c) => c.stopped || c.look === 'in_progress' || c.look === 'failed')
  if (cur) return cur.id
  return run.phase === 'done' ? '06' : '00'
}

export function Run({
  run,
  notFound,
  agentKey,
  now,
}: {
  run: RunDetail | null
  notFound: boolean
  agentKey: string | null
  now: number
}) {
  const [step, setStep] = useState<string | null>(null)
  const agents = run?.agents?.items
  const selectedAgent = useMemo(() => agents?.find((a) => a.key === agentKey) ?? null, [agents, agentKey])

  // Opening #/run/<id>/agent/<key> shows that agent's phase.
  useEffect(() => {
    if (selectedAgent) {
      const col = columnOfPhase(selectedAgent.phase)
      if (col) setStep(col)
    }
  }, [selectedAgent])

  if (notFound) {
    return (
      <div className="py-24 text-center">
        <p className="text-[15px] font-medium">No such run.</p>
        <a href="#/" className="mt-2 inline-block text-blue-300 hover:underline">
          Back to all runs
        </a>
      </div>
    )
  }
  if (!run) return <div className="py-24 text-center text-muted-foreground">Loading run…</div>

  const selected = step ?? currentStep(run)
  const column = (run.columns ?? []).find((c) => c.id === selected)
  const phase = phaseOfColumn(selected)
  const phaseAgents = (agents ?? []).filter((a) => a.phase === phase)
  const pr = safeUrl(run.pr_url)
  // The agent named in the hash, if it is in this phase; else the newest
  // running or waiting one, else the newest.
  const shown =
    (selectedAgent && selectedAgent.phase === phase ? selectedAgent : null) ??
    [...phaseAgents].reverse().find((a) => a.state !== 'done') ??
    phaseAgents[phaseAgents.length - 1] ??
    null
  const counts = { running: 0, waiting: 0 }
  for (const a of phaseAgents) if (a.state === 'running' || a.state === 'waiting') counts[a.state] += 1

  return (
    <div className="space-y-5">
      <header className="space-y-3">
        <a href="#/" className="inline-flex items-center gap-1 text-xs text-muted-foreground hover:text-foreground">
          <ArrowLeft className="size-3.5" aria-hidden /> All runs
        </a>
        <div className="flex flex-wrap items-center gap-3">
          <StatusBadge status={run.status} />
          <h1 className="min-w-0 truncate text-lg font-semibold tracking-tight">
            <span className="text-muted-foreground">{run.repo_name}</span>
            <span className="px-1.5 text-neutral-600">/</span>
            <span>{run.slug || 'unnamed'}</span>
          </h1>
          {run.evaluation && (
            <Badge variant="outline" className="h-6 rounded-md border-amber-500/40 px-2 text-amber-300">
              Evaluation PR
            </Badge>
          )}
          {run.where && run.where !== 'local' && (
            <Badge variant="outline" className="h-6 rounded-md px-2 text-muted-foreground">
              container {run.where}
            </Badge>
          )}
          {pr && (
            <Button
              variant="outline"
              size="sm"
              className="ml-auto"
              nativeButton={false}
              render={<a href={pr} target="_blank" rel="noreferrer" />}
            >
              <GitPullRequest aria-hidden /> Pull request {prLabel(pr)}
            </Button>
          )}
        </div>
        <div className="flex flex-wrap gap-x-5 gap-y-1 text-xs">
          <Meta label="Phase">{phaseTitle(run.phase)}</Meta>
          {run.round != null && (
            <Meta label="Round">
              {run.round}/{run.round_cap ?? '?'}
            </Meta>
          )}
          {run.mode && <Meta label="Mode">{run.mode}</Meta>}
          <Meta label="Started">
            <span title={dateTime(run.started_at)}>{ago(run.started_at, now)}</span>
          </Meta>
          <Meta label="Last activity">
            <span title={dateTime(run.last_activity)}>{ago(run.last_activity, now)}</span>
          </Meta>
          {run.open_agents > 0 && <Meta label="Open agents">{run.open_agents}</Meta>}
        </div>
        {run.errors?.length > 0 && (
          <div role="status" className="flex gap-2.5 rounded-lg border border-amber-500/40 bg-amber-500/[0.07] p-3 text-xs">
            <TriangleAlert className="size-4 shrink-0 text-amber-400" aria-hidden />
            <ul className="space-y-0.5">
              {run.errors.map((e, i) => (
                <li key={i}>
                  <span className="text-amber-200">Can't read {e.file}:</span>{' '}
                  <span className="text-muted-foreground">{e.message}</span>
                </li>
              ))}
            </ul>
          </div>
        )}
      </header>

      {run.stall && <StallCallout stall={run.stall} />}

      <section aria-label="Phases" className="space-y-2">
        <PhaseStepper columns={run.columns ?? []} selected={selected} onSelect={setStep} />
        {column && column.items.length > 0 && (
          <div className="flex flex-wrap gap-x-5 gap-y-1 rounded-md border border-border bg-card px-3 py-2 text-xs">
            {column.items.map((it, i) => {
              const href = safeUrl(it.href)
              return (
                <span key={i} className="inline-flex items-baseline gap-1.5">
                  <span className="text-muted-foreground">{it.label}</span>
                  {href ? (
                    <a href={href} target="_blank" rel="noreferrer" className="text-blue-300 hover:underline">
                      {it.value}
                    </a>
                  ) : (
                    <span className={it.na ? 'text-muted-foreground italic' : 'text-foreground'}>{it.value}</span>
                  )}
                  {it.mtime && <span className="text-muted-foreground">· {ago(it.mtime, now)}</span>}
                </span>
              )
            })}
          </div>
        )}
      </section>

      <section aria-label="Agents" className="overflow-hidden rounded-lg border border-border bg-card">
        <div className="flex h-11 items-center gap-2 border-b border-border px-4">
          <Bot className="size-4 text-muted-foreground" aria-hidden />
          <span className="font-semibold">Agents</span>
          <span className="text-xs text-muted-foreground">· {column?.title ?? phaseTitle(phase)}</span>
          {agents && (
            <span className="ml-auto text-xs text-muted-foreground tabular-nums">
              {phaseAgents.length} total
              {counts.running > 0 && <span className="text-blue-400"> · {counts.running} running</span>}
              {counts.waiting > 0 && <span className="text-neutral-300"> · {counts.waiting} waiting</span>}
              {run.agents?.truncated && <span> · older agents not shown</span>}
            </span>
          )}
        </div>
        {!run.agents ? (
          <p className="px-4 py-10 text-center text-muted-foreground">
            Agent list unavailable: this run is served by an older verk.
          </p>
        ) : phaseAgents.length === 0 ? (
          <AgentList runId={run.id} agents={[]} selected={null} now={now} />
        ) : (
          <div className="grid h-[460px] grid-cols-[minmax(0,2fr)_minmax(0,3fr)]">
            <div className="min-h-0 overflow-y-auto border-r border-border">
              <AgentList runId={run.id} agents={phaseAgents} selected={shown?.key ?? null} now={now} />
            </div>
            <div className="min-h-0 bg-background/30">
              <AgentDetail agent={shown} now={now} />
            </div>
          </div>
        )}
      </section>

      <ChecksCard evidence={run.evidence} />
      <DecisionsCard decisions={run.decisions} />
      <ActivityCard runId={run.id} events={run.events} agents={agents} now={now} />
    </div>
  )
}
