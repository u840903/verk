import { OctagonAlert } from 'lucide-react'
import { Badge } from '@/components/ui/badge'
import type { Stall } from '@/lib/api'

export function StallCallout({ stall }: { stall: Stall }) {
  return (
    <section
      role="alert"
      className="rounded-lg border border-red-500/40 bg-red-500/[0.07] p-4"
    >
      <div className="flex items-start gap-3">
        <OctagonAlert className="mt-0.5 size-4 shrink-0 text-red-400" aria-hidden />
        <div className="min-w-0 flex-1 space-y-3">
          <div>
            <div className="flex items-center gap-2 text-xs">
              <span className="font-medium tracking-wide text-red-300 uppercase">Stalled · {stall.reason}</span>
              {typeof stall.rounds_run === 'number' && (stall.reason === 'repeat' || stall.reason === 'cap') && (
                <span className="text-muted-foreground tabular-nums">{stall.rounds_run} rounds run</span>
              )}
            </div>
            <p className="mt-1 text-[13px] leading-5 break-words text-foreground">{stall.question}</p>
          </div>
          {stall.failing.length > 0 && (
            <ul className="space-y-1 rounded-md border border-red-500/20 bg-background/40 p-2.5 font-mono text-xs">
              {stall.failing.map((f) => (
                <li key={f.id} className="flex gap-2">
                  <span className="shrink-0 font-semibold text-red-300">{f.id}</span>
                  <span className="min-w-0 break-words text-muted-foreground">{f.first_error_line || 'no error line'}</span>
                </li>
              ))}
            </ul>
          )}
          <div className="flex flex-wrap items-center gap-2">
            {stall.choices.map((c) => (
              <Badge key={c} variant="outline" className="h-6 rounded-md px-2 text-xs">
                {c}
              </Badge>
            ))}
            <span className="text-xs text-muted-foreground">Answer in the Claude session.</span>
          </div>
        </div>
      </div>
    </section>
  )
}
