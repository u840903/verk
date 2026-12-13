import {
  CircleCheck,
  CircleDashed,
  CircleSlash,
  Hourglass,
  LoaderCircle,
  MessageCircle,
  MoonStar,
  OctagonAlert,
  type LucideIcon,
} from 'lucide-react'
import type { AgentState, RunStatus } from '@/lib/api'
import { cn } from '@/lib/utils'

const STATUS: Record<RunStatus, { label: string; icon: LucideIcon; tone: string; spin?: boolean }> = {
  running: { label: 'Running', icon: LoaderCircle, tone: 'text-blue-400', spin: true },
  with_you: { label: 'With you', icon: MessageCircle, tone: 'text-sky-300' },
  silent: { label: 'Silent', icon: MoonStar, tone: 'text-amber-400' },
  stalled: { label: 'Stalled', icon: OctagonAlert, tone: 'text-red-400' },
  done: { label: 'Done', icon: CircleCheck, tone: 'text-emerald-400' },
  stopped: { label: 'Stopped', icon: CircleSlash, tone: 'text-muted-foreground' },
  missing: { label: 'Missing', icon: CircleDashed, tone: 'text-muted-foreground' },
}

export function statusInfo(status: string) {
  return STATUS[status as RunStatus] ?? STATUS.missing
}

export function StatusBadge({
  status,
  className,
  bare = false,
}: {
  status: string
  className?: string
  bare?: boolean
}) {
  const s = statusInfo(status)
  const Icon = s.icon
  return (
    <span
      className={cn(
        'inline-flex items-center gap-1.5 font-medium whitespace-nowrap',
        !bare && 'h-6 rounded-md border border-border bg-secondary/60 px-2 text-xs',
        s.tone,
        className,
      )}
    >
      <Icon className={cn('size-3.5 shrink-0', s.spin && 'animate-[spin_2.4s_linear_infinite]')} aria-hidden />
      <span className={cn(bare && 'text-foreground')}>{s.label}</span>
    </span>
  )
}

const AGENT: Record<AgentState, { label: string; icon: LucideIcon; tone: string; spin?: boolean }> = {
  running: { label: 'running', icon: LoaderCircle, tone: 'text-blue-400', spin: true },
  waiting: { label: 'waiting', icon: Hourglass, tone: 'text-neutral-300' },
  done: { label: 'done', icon: CircleCheck, tone: 'text-emerald-400' },
}

export function AgentStateIcon({ state, withLabel = false }: { state: AgentState; withLabel?: boolean }) {
  const s = AGENT[state] ?? AGENT.done
  const Icon = s.icon
  return (
    <span className={cn('inline-flex items-center gap-1.5 text-xs font-medium', s.tone)}>
      <Icon className={cn('size-3.5 shrink-0', s.spin && 'animate-[spin_2.4s_linear_infinite]')} aria-hidden />
      <span className={withLabel ? '' : 'sr-only'}>{s.label}</span>
    </span>
  )
}
