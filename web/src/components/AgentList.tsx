import { CircleHelp, CornerDownRight } from 'lucide-react'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import type { Agent } from '@/lib/api'
import { duration, parseTs, shortType } from '@/lib/format'
import { runHref } from '@/lib/route'
import { cn } from '@/lib/utils'
import { AgentStateIcon } from './StatusBadge'

export function elapsed(agent: Agent, now: number): string {
  const start = parseTs(agent.started_at)
  if (start === null) return ''
  const end = agent.state === 'done' ? (parseTs(agent.finished_at) ?? now) : now
  return duration(end - start)
}

export function AgentList({
  runId,
  agents,
  selected,
  now,
}: {
  runId: string
  agents: Agent[]
  selected: string | null
  now: number
}) {
  if (!agents.length) {
    return <div className="px-4 py-10 text-center text-muted-foreground">No agents in this phase.</div>
  }
  return (
    <ul className="divide-y divide-border">
      {agents.map((a) => {
        const active = a.key === selected
        return (
          <li key={a.key}>
            <a
              href={runHref(runId, a.key)}
              aria-current={active ? 'true' : undefined}
              className={cn(
                'relative flex flex-col gap-0.5 px-4 py-2.5 outline-none transition-colors focus-visible:bg-accent/60',
                active ? 'bg-blue-500/10' : 'hover:bg-accent/50',
              )}
            >
              {active && <span className="absolute inset-y-0 left-0 w-0.5 bg-blue-500" aria-hidden />}
              <span className="flex items-center gap-2">
                <AgentStateIcon state={a.state} />
                <span className="truncate font-medium text-foreground">{shortType(a.agent_type)}</span>
                {a.uncertain && (
                  <Tooltip>
                    <TooltipTrigger
                      render={<span />}
                      className="inline-flex text-amber-400"
                      aria-label="Pairing uncertain"
                    >
                      <CircleHelp className="size-3.5" aria-hidden />
                    </TooltipTrigger>
                    <TooltipContent>
                      Two agents of this type ran at once; the finish shown here is a guess.
                    </TooltipContent>
                  </Tooltip>
                )}
                <span className="ml-auto shrink-0 text-xs text-muted-foreground tabular-nums">{elapsed(a, now)}</span>
              </span>
              <span className="flex items-center gap-2 pl-[22px] text-xs text-muted-foreground">
                <span
                  className={cn(
                    'shrink-0',
                    a.state === 'running' && 'text-blue-400',
                    a.state === 'waiting' && 'text-neutral-300',
                    a.state === 'done' && 'text-emerald-400',
                  )}
                >
                  {a.state}
                </span>
                {a.description && <span className="truncate">{a.description}</span>}
              </span>
              {(a.parent_type || a.children.started > 0) && (
                <span className="flex items-center gap-3 pl-[22px] text-xs text-muted-foreground">
                  {a.parent_type && (
                    <span className="inline-flex items-center gap-1">
                      <CornerDownRight className="size-3" aria-hidden />
                      via {shortType(a.parent_type).replace(/^egm-/, '')}
                    </span>
                  )}
                  {a.children.started > 0 && (
                    <span className="tabular-nums">
                      {a.children.started} started, {a.children.done} done
                    </span>
                  )}
                </span>
              )}
            </a>
          </li>
        )
      })}
    </ul>
  )
}
