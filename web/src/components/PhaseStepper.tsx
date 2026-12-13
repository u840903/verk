import { Check, X } from 'lucide-react'
import type { Column } from '@/lib/api'
import { PHASES, type StepLook } from '@/lib/phases'
import { cn } from '@/lib/utils'

const LOOK_WORD: Record<StepLook, string> = {
  done: 'done',
  in_progress: 'in progress',
  failed: 'failed',
  stopped: 'stopped',
  not_reached: 'not reached',
  na: 'not applicable',
}

function dotClass(look: StepLook) {
  switch (look) {
    case 'done':
      return 'bg-emerald-500/90 border-emerald-500/90'
    case 'in_progress':
      return 'bg-blue-500 border-blue-500 ring-2 ring-blue-500/30'
    case 'failed':
      return 'bg-red-500 border-red-500 ring-2 ring-red-500/30'
    case 'stopped':
      return 'bg-neutral-500 border-neutral-500'
    case 'na':
      return 'border-dashed border-neutral-600 bg-transparent'
    default:
      return 'border-neutral-600 bg-transparent'
  }
}

// Seven dots for a dashboard row, labelled for screen readers and on hover,
// with the current step's name beside them.
export function MiniStepper({ looks, label }: { looks: StepLook[]; label: string }) {
  const text = PHASES.map((p, i) => `${p.id} ${p.title}: ${LOOK_WORD[looks[i]]}`).join(', ')
  return (
    <div className="flex items-center gap-2.5" role="img" aria-label={text} title={text}>
      <div className="flex items-center gap-1">
        {PHASES.map((p, i) => (
          <span key={p.id} className="flex items-center">
            <span className={cn('block size-2 rounded-full border', dotClass(looks[i]))} />
            {i < PHASES.length - 1 && (
              <span className={cn('ml-1 block h-px w-1.5', looks[i] === 'done' ? 'bg-emerald-500/50' : 'bg-neutral-700')} />
            )}
          </span>
        ))}
      </div>
      <span className="w-28 truncate text-xs text-muted-foreground">{label}</span>
    </div>
  )
}

function StepIcon({ look }: { look: StepLook }) {
  const base = 'flex size-5 shrink-0 items-center justify-center rounded-full border text-[10px]'
  if (look === 'done')
    return (
      <span className={cn(base, 'border-emerald-500/60 bg-emerald-500/15 text-emerald-400')}>
        <Check className="size-3" aria-hidden />
      </span>
    )
  if (look === 'failed')
    return (
      <span className={cn(base, 'border-red-500/70 bg-red-500/15 text-red-400')}>
        <X className="size-3" aria-hidden />
      </span>
    )
  if (look === 'stopped')
    return (
      <span className={cn(base, 'border-neutral-500 bg-neutral-500/20 text-neutral-300')}>
        <X className="size-3" aria-hidden />
      </span>
    )
  if (look === 'in_progress')
    return (
      <span className={cn(base, 'border-blue-500 bg-blue-500/15')}>
        <span className="size-2 animate-pulse rounded-full bg-blue-400" />
      </span>
    )
  return <span className={cn(base, 'border-neutral-600', look === 'na' && 'border-dashed')} />
}

// The run page's stepper: seven clickable steps; 02 to 06 carry an
// "unattended" bracket.
export function PhaseStepper({
  columns,
  selected,
  onSelect,
}: {
  columns: Column[]
  selected: string | null
  onSelect: (id: string) => void
}) {
  const firstUnattended = columns.findIndex((c) => c.unattended)
  return (
    <div className="overflow-x-auto">
      <div className="min-w-[860px]">
        <div className="grid grid-cols-7 gap-1 pb-1.5 text-[11px] font-medium tracking-wide text-muted-foreground uppercase">
          <div className="col-span-2 flex items-center gap-2 pr-2">
            <span>attended</span>
            <span className="h-px flex-1 bg-border" />
          </div>
          <div className={cn('col-span-5 flex items-center gap-2 pl-1', firstUnattended < 0 && 'invisible')}>
            <span className="h-2 w-px bg-neutral-600" />
            <span>unattended</span>
            <span className="h-px flex-1 bg-neutral-700" />
            <span className="h-2 w-px bg-neutral-600" />
          </div>
        </div>
        <ol className="grid grid-cols-7 gap-1">
          {columns.map((c) => {
            const look: StepLook = c.stopped ? 'stopped' : c.look
            const active = c.id === selected
            return (
              <li key={c.id}>
                <button
                  type="button"
                  onClick={() => onSelect(c.id)}
                  aria-pressed={active}
                  className={cn(
                    'group flex w-full items-center gap-2.5 rounded-md border px-2.5 py-2 text-left transition-colors outline-none focus-visible:ring-2 focus-visible:ring-ring/60',
                    active
                      ? 'border-blue-500/60 bg-blue-500/10'
                      : 'border-border bg-card hover:border-neutral-600 hover:bg-accent',
                  )}
                >
                  <StepIcon look={look} />
                  <span className="min-w-0">
                    <span className="block truncate text-[13px] font-medium text-foreground">
                      <span className="mr-1.5 font-mono text-[11px] text-muted-foreground tabular-nums">{c.id}</span>
                      {c.title}
                    </span>
                    <span
                      className={cn(
                        'block truncate text-xs',
                        look === 'failed' ? 'text-red-400' : look === 'in_progress' ? 'text-blue-400' : 'text-muted-foreground',
                      )}
                    >
                      {c.stopped ? 'stopped here' : LOOK_WORD[look]}
                      {c.badge === 'evaluation' && <span className="ml-1 text-amber-400">· evaluation</span>}
                    </span>
                  </span>
                </button>
              </li>
            )
          })}
        </ol>
      </div>
    </div>
  )
}
