import {
  Bot,
  BotOff,
  CircleCheck,
  CircleX,
  Flag,
  GitCommitVertical,
  GitPullRequest,
  MessageSquareReply,
  OctagonAlert,
  Play,
  Rocket,
  Snowflake,
  SquareTerminal,
  UserRound,
  type LucideIcon,
} from 'lucide-react'
import type { Agent, RunEvent } from '@/lib/api'
import { ago, clock, shortType } from '@/lib/format'
import { runHref } from '@/lib/route'
import { cn } from '@/lib/utils'
import { SectionCard } from './SectionCard'

function look(e: RunEvent): { icon: LucideIcon; tone: string; label: string } {
  const passed = e.passed === true
  switch (e.kind) {
    case 'run_started':
      return { icon: Rocket, tone: 'text-blue-300', label: 'Run' }
    case 'phase':
      return { icon: Flag, tone: 'text-foreground', label: 'Phase' }
    case 'session':
      return { icon: UserRound, tone: 'text-muted-foreground', label: 'Session' }
    case 'freeze':
      return { icon: Snowflake, tone: 'text-sky-300', label: 'Freeze' }
    case 'stall_raised':
      return { icon: OctagonAlert, tone: 'text-red-400', label: 'Stall' }
    case 'stall_answered':
      return { icon: MessageSquareReply, tone: 'text-foreground', label: 'Answer' }
    case 'verify_started':
      return { icon: Play, tone: 'text-muted-foreground', label: 'Verify' }
    case 'verify_finished':
      return passed
        ? { icon: CircleCheck, tone: 'text-emerald-400', label: 'Verify' }
        : { icon: CircleX, tone: 'text-red-400', label: 'Verify' }
    case 'check_started':
      return { icon: SquareTerminal, tone: 'text-muted-foreground', label: 'Check' }
    case 'check_finished':
      return passed
        ? { icon: CircleCheck, tone: 'text-emerald-400', label: 'Check' }
        : { icon: CircleX, tone: 'text-red-400', label: 'Check' }
    case 'agent_started':
      return { icon: Bot, tone: 'text-blue-300', label: 'Agent' }
    case 'agent_finished':
      return { icon: BotOff, tone: 'text-muted-foreground', label: 'Agent' }
    case 'pr_opened':
      return { icon: GitPullRequest, tone: 'text-emerald-400', label: 'PR' }
    default:
      return { icon: GitCommitVertical, tone: 'text-muted-foreground', label: e.kind }
  }
}

// Agent start events and agent list entries share (ts, type, ordinal among
// starts with the same ts and type); the server's key is a hash of that.
function agentLinks(events: RunEvent[], agents: Agent[] | undefined) {
  const byStart = new Map<string, string>()
  const byFinish = new Map<string, string>()
  const ordinal = new Map<string, number>()
  for (const a of agents ?? []) {
    const slot = `${a.started_at}|${a.agent_type}`
    const n = ordinal.get(slot) ?? 0
    ordinal.set(slot, n + 1)
    byStart.set(`${slot}|${n}`, a.key)
    if (a.finished_at) byFinish.set(`${a.finished_at}|${a.agent_type}`, a.key)
  }
  const seen = new Map<string, number>()
  const links = new Map<RunEvent, string>()
  for (let i = events.length - 1; i >= 0; i--) {
    const e = events[i]
    if (e.kind === 'agent_started') {
      const slot = `${e.ts}|${e.agent_type}`
      const n = seen.get(slot) ?? 0
      seen.set(slot, n + 1)
      const key = byStart.get(`${slot}|${n}`)
      if (key) links.set(e, key)
    } else if (e.kind === 'agent_finished') {
      const key = byFinish.get(`${e.ts}|${e.agent_type}`)
      if (key) links.set(e, key)
    }
  }
  return links
}

function text(e: RunEvent): string {
  if (e.kind === 'agent_started') {
    const desc = typeof e.description === 'string' && e.description ? `: ${e.description}` : ''
    return `${shortType(e.agent_type as string | null)} started${desc}`
  }
  if (e.kind === 'agent_finished') return `${shortType(e.agent_type as string | null)} finished`
  return e.summary || e.kind
}

export function ActivityCard({
  runId,
  events,
  agents,
  now,
}: {
  runId: string
  events: RunEvent[] | undefined
  agents: Agent[] | undefined
  now: number
}) {
  const list = (events ?? []).filter((e) => e && typeof e === 'object')
  const links = agentLinks(list, agents)
  const states = new Map((agents ?? []).map((a) => [a.key, a.state]))
  return (
    <SectionCard title="Activity" meta={list.length ? `latest ${list.length}` : undefined}>
      {list.length === 0 ? (
        <p className="px-4 py-6 text-muted-foreground">No activity logged yet.</p>
      ) : (
        <ul className="py-1">
          {list.map((e, i) => {
            const l = look(e)
            const Icon = l.icon
            const key = links.get(e)
            const state = key ? states.get(key) : e.open === true ? 'running' : undefined
            const body = (
              <>
                <Icon className={cn('size-3.5 shrink-0', l.tone)} aria-hidden />
                <span className="w-14 shrink-0 text-xs text-muted-foreground">{l.label}</span>
                <span className="min-w-0 flex-1 truncate">{text(e)}</span>
                {e.kind === 'agent_started' && state && state !== 'done' && (
                  <span className={cn('shrink-0 text-xs', state === 'running' ? 'text-blue-400' : 'text-neutral-300')}>
                    {state}
                  </span>
                )}
                <span className="w-16 shrink-0 text-right text-xs text-muted-foreground tabular-nums" title={clock(e.ts)}>
                  {ago(e.ts, now)}
                </span>
              </>
            )
            const cls = 'flex h-8 items-center gap-2.5 px-4'
            return (
              <li key={`${e.ts}-${e.kind}-${i}`}>
                {key ? (
                  <a href={runHref(runId, key)} className={cn(cls, 'outline-none hover:bg-accent/40 focus-visible:bg-accent/40')}>
                    {body}
                  </a>
                ) : (
                  <div className={cls}>{body}</div>
                )}
              </li>
            )
          })}
        </ul>
      )}
    </SectionCard>
  )
}
