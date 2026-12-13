import { ChevronRight, ExternalLink } from 'lucide-react'
import { Badge } from '@/components/ui/badge'
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from '@/components/ui/collapsible'
import type { Decision } from '@/lib/api'
import { safeUrl } from '@/lib/format'
import { cn } from '@/lib/utils'
import { SectionCard } from './SectionCard'

function sourceStyle(source: string) {
  const s = source.toLowerCase()
  if (s.startsWith('judgment')) return 'border-amber-500/30 bg-amber-500/10 text-amber-300'
  if (s.startsWith('research')) return 'border-blue-500/30 bg-blue-500/10 text-blue-300'
  return 'border-border text-muted-foreground'
}

function DecisionRow({ d }: { d: Decision }) {
  if (d.raw !== undefined) {
    return (
      <li className="px-4 py-2.5">
        <div className="mb-1 text-xs text-muted-foreground">{d.n != null ? `D${d.n} · ` : ''}unparsed entry</div>
        <pre className="font-mono text-xs whitespace-pre-wrap text-muted-foreground">{d.raw}</pre>
      </li>
    )
  }
  const source = String(d.source ?? '').replace(/`/g, '')
  return (
    <li>
      <Collapsible>
        <CollapsibleTrigger className="group grid w-full grid-cols-[16px_44px_minmax(0,1fr)_auto] items-start gap-2 px-4 py-2.5 text-left outline-none hover:bg-accent/40 focus-visible:bg-accent/40">
          <ChevronRight
            className="mt-0.5 size-3.5 text-muted-foreground transition-transform group-data-[panel-open]:rotate-90"
            aria-hidden
          />
          <span className="font-mono text-xs leading-5 text-muted-foreground tabular-nums">D{d.n}</span>
          <span className="min-w-0">
            <span className="block text-foreground">{d.question}</span>
            <span className="block truncate text-xs text-muted-foreground group-data-[panel-open]:whitespace-normal">
              Chosen: {d.chosen}
            </span>
          </span>
          <Badge variant="outline" className={cn('h-5 max-w-56 rounded px-1.5 text-[11px]', sourceStyle(source))}>
            <span className="truncate">{source.split(':')[0] || 'unknown'}</span>
          </Badge>
        </CollapsibleTrigger>
        <CollapsibleContent>
          <div className="space-y-2 pr-4 pb-3 pl-[86px] text-[13px]">
            <p className="text-muted-foreground">
              <span className="text-foreground">Why: </span>
              {d.why}
            </p>
            {source && <p className="text-xs text-muted-foreground">Source: {source}</p>}
            {d.evidence && d.evidence.length > 0 && (
              <ul className="space-y-1">
                {d.evidence.map((e, i) => {
                  const href = safeUrl(e.url)
                  return (
                    <li key={i} className="text-xs">
                      {href ? (
                        <a
                          href={href}
                          target="_blank"
                          rel="noreferrer"
                          className="inline-flex items-center gap-1 text-blue-300 hover:text-blue-200 hover:underline"
                        >
                          {e.title}
                          <ExternalLink className="size-3" aria-hidden />
                        </a>
                      ) : (
                        <span>{e.title}</span>
                      )}
                    </li>
                  )
                })}
              </ul>
            )}
          </div>
        </CollapsibleContent>
      </Collapsible>
    </li>
  )
}

export function DecisionsCard({ decisions }: { decisions: Decision[] | undefined }) {
  const list = decisions ?? []
  return (
    <SectionCard title="Decisions" meta={list.length || undefined}>
      {list.length === 0 ? (
        <p className="px-4 py-6 text-muted-foreground">No decisions logged yet.</p>
      ) : (
        <ul className="divide-y divide-border">
          {list.map((d, i) => (
            <DecisionRow key={`${d.n}-${i}`} d={d} />
          ))}
        </ul>
      )}
    </SectionCard>
  )
}
