import { TopBar, type Crumb } from '@/components/TopBar'
import { Dashboard } from '@/pages/Dashboard'
import { Run } from '@/pages/Run'
import { usePoll, type RunDetail, type RunsPayload } from '@/lib/api'
import { useNow } from '@/lib/format'
import { useHashRoute } from '@/lib/route'

function DashboardView() {
  const poll = usePoll<RunsPayload>('/api/runs')
  const now = useNow()
  return (
    <Shell crumbs={[{ label: 'Runs' }]} lastOk={poll.lastOk} down={poll.down} now={now}>
      <Dashboard data={poll.data} now={now} />
    </Shell>
  )
}

function RunView({ id, agent }: { id: string; agent: string | null }) {
  const poll = usePoll<RunDetail>(`/api/runs/${encodeURIComponent(id)}`)
  const now = useNow()
  const run = poll.data
  const crumbs: Crumb[] = [{ label: 'Runs', href: '#/' }]
  if (run) crumbs.push({ label: run.repo_name }, { label: run.slug || 'unnamed' })
  return (
    <Shell crumbs={crumbs} lastOk={poll.lastOk} down={poll.down} now={now}>
      <Run run={run} notFound={poll.notFound} agentKey={agent} now={now} />
    </Shell>
  )
}

function Shell({
  crumbs,
  lastOk,
  down,
  now,
  children,
}: {
  crumbs: Crumb[]
  lastOk: number | null
  down: boolean
  now: number
  children: React.ReactNode
}) {
  return (
    <div className="min-h-screen">
      <TopBar crumbs={crumbs} lastOk={lastOk} down={down} now={now} />
      <main className="mx-auto max-w-[1280px] px-6 py-6">{children}</main>
    </div>
  )
}

export default function App() {
  const route = useHashRoute()
  if (route.view === 'run') return <RunView key={route.id} id={route.id} agent={route.agent} />
  return <DashboardView />
}
