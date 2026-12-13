import { useState } from 'react'
import { ChevronDown } from 'lucide-react'
import { RunRow } from '@/components/RunRow'
import type { RunSummary, RunsPayload } from '@/lib/api'
import { parseTs } from '@/lib/format'

const FINISHED_WINDOW_MS = 72 * 3600 * 1000
const ATTENTION = ['stalled', 'silent']
const ACTIVE = ['running', 'with_you']

function Group({
  title,
  runs,
  now,
  empty,
  tone,
  children,
}: {
  title: string
  runs: RunSummary[]
  now: number
  empty?: string
  tone?: string
  children?: React.ReactNode
}) {
  return (
    <section aria-label={title}>
      <h2 className="flex h-9 items-center gap-2 border-b border-border bg-secondary/40 px-4 text-xs font-semibold">
        <span className={tone ?? 'text-foreground'}>{title}</span>
        <span className="text-muted-foreground tabular-nums">{runs.length}</span>
      </h2>
      {runs.length === 0 ? (
        empty ? <p className="px-4 py-3 text-xs text-muted-foreground">{empty}</p> : null
      ) : (
        <ul className="divide-y divide-border">
          {runs.map((r) => (
            <RunRow key={r.id} run={r} now={now} />
          ))}
        </ul>
      )}
      {children}
    </section>
  )
}

function containerLine(containers: RunsPayload['containers']) {
  return containers
    .map((c) => `${c.name} ${c.state === 'ok' ? 'connected' : c.state === 'no_port' ? 'has no live port (recreate it to get one)' : 'unreachable'}`)
    .join(' · ')
}

export function Dashboard({ data, now }: { data: RunsPayload | null; now: number }) {
  const [showOlder, setShowOlder] = useState(false)
  if (!data) {
    return <div className="py-24 text-center text-muted-foreground">Loading runs…</div>
  }
  const runs = (Array.isArray(data.runs) ? data.runs : []).filter((r) => r && typeof r === 'object')
  const containers = Array.isArray(data.containers) ? data.containers : []
  if (runs.length === 0) {
    return (
      <div className="py-24 text-center">
        <p className="text-[15px] font-medium text-foreground">No verk runs yet.</p>
        <p className="mt-1 text-muted-foreground">
          Start one with <code className="rounded bg-secondary px-1 font-mono text-foreground">/verk</code>.
        </p>
        {containers.length > 0 && <p className="mt-6 text-xs text-muted-foreground">Containers: {containerLine(containers)}</p>}
      </div>
    )
  }
  const attention = runs.filter((r) => ATTENTION.includes(r.status))
  const active = runs.filter((r) => ACTIVE.includes(r.status))
  const finished = runs.filter((r) => !ATTENTION.includes(r.status) && !ACTIVE.includes(r.status))
  const recent = finished.filter((r) => now - (parseTs(r.last_activity) ?? 0) <= FINISHED_WINDOW_MS)
  const older = finished.filter((r) => now - (parseTs(r.last_activity) ?? 0) > FINISHED_WINDOW_MS)
  return (
    <div className="space-y-6">
      <div className="overflow-hidden rounded-lg border border-border bg-card">
        {attention.length > 0 && <Group title="Needs attention" runs={attention} now={now} tone="text-red-300" />}
        <Group title="Active" runs={active} now={now} empty="No active runs." />
        <Group title="Finished" runs={showOlder ? [...recent, ...older] : recent} now={now} empty={older.length ? undefined : 'Nothing finished in the last 72 hours.'}>
          {older.length > 0 && (
            <button
              type="button"
              onClick={() => setShowOlder((v) => !v)}
              className="flex h-9 w-full items-center gap-1.5 border-t border-border px-4 text-xs text-muted-foreground outline-none hover:bg-accent/40 hover:text-foreground focus-visible:bg-accent/40"
            >
              <ChevronDown className={showOlder ? 'size-3.5 rotate-180' : 'size-3.5'} aria-hidden />
              {showOlder ? 'Hide older' : `Show ${older.length} older`}
            </button>
          )}
        </Group>
      </div>
      {containers.length > 0 && (
        <footer className="text-xs text-muted-foreground">Containers: {containerLine(containers)}</footer>
      )}
    </div>
  )
}
