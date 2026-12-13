import { Bot, Container, GitPullRequest } from 'lucide-react'
import type { RunSummary } from '@/lib/api'
import { ago, prLabel, safeUrl } from '@/lib/format'
import { phaseTitle, summaryLooks } from '@/lib/phases'
import { runHref } from '@/lib/route'
import { MiniStepper } from './PhaseStepper'
import { StatusBadge } from './StatusBadge'

export function RunRow({ run, now }: { run: RunSummary; now: number }) {
  const looks = summaryLooks(run.current_column, run.status, run.phase)
  const pr = safeUrl(run.pr_url)
  const container = run.where && run.where !== 'local' ? run.where : null
  return (
    <li className="group relative">
      <a
        href={runHref(run.id)}
        className="grid h-11 grid-cols-[112px_minmax(0,1fr)_220px_76px_64px_72px_56px] items-center gap-3 px-4 outline-none hover:bg-accent/60 focus-visible:bg-accent/60"
      >
        <StatusBadge status={run.status} bare className="text-xs" />
        <span className="flex min-w-0 items-center gap-2">
          <span className="truncate">
            <span className="text-muted-foreground">{run.repo_name || '?'}</span>
            <span className="px-1 text-neutral-600">/</span>
            <span className="font-medium text-foreground">{run.slug || 'unnamed'}</span>
          </span>
          {run.evaluation && (
            <span className="shrink-0 rounded border border-amber-500/40 px-1.5 text-[11px] text-amber-300">evaluation</span>
          )}
          {container && (
            <span className="flex shrink-0 items-center gap-1 rounded border border-border px-1.5 text-[11px] text-muted-foreground">
              <Container className="size-3" aria-hidden />
              {container}
            </span>
          )}
        </span>
        <MiniStepper looks={looks} label={phaseTitle(run.phase)} />
        <span className="text-xs text-muted-foreground tabular-nums">
          {run.open_agents > 0 && (
            <span className="inline-flex items-center gap-1 text-blue-300">
              <Bot className="size-3.5" aria-hidden />
              {run.open_agents} {run.open_agents === 1 ? 'agent' : 'agents'}
            </span>
          )}
        </span>
        <span className="text-xs text-muted-foreground tabular-nums">
          {run.phase === 'implement' && run.round != null ? `round ${run.round}/${run.round_cap ?? '?'}` : ''}
        </span>
        <span className="text-right text-xs text-muted-foreground tabular-nums" title={run.last_activity ?? ''}>
          {ago(run.last_activity, now)}
        </span>
        <span className="text-right text-xs" />
      </a>
      {pr && (
        <a
          href={pr}
          target="_blank"
          rel="noreferrer"
          className="absolute top-1/2 right-4 inline-flex -translate-y-1/2 items-center gap-1 rounded px-1 text-xs text-blue-300 tabular-nums hover:text-blue-200 hover:underline"
        >
          <GitPullRequest className="size-3.5" aria-hidden />
          {prLabel(pr)}
        </a>
      )}
    </li>
  )
}
