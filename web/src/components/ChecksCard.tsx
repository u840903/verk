import { Badge } from '@/components/ui/badge'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import type { CheckResult, Evidence } from '@/lib/api'
import { cn } from '@/lib/utils'
import { SectionCard } from './SectionCard'
import { Sparkline } from './Sparkline'

function Result({ value }: { value: CheckResult }) {
  if (value === null) return <span className="text-muted-foreground">–</span>
  const style =
    value === 'pass'
      ? 'border-emerald-500/30 bg-emerald-500/10 text-emerald-300'
      : value === 'fail'
        ? 'border-red-500/30 bg-red-500/10 text-red-300'
        : 'border-amber-500/30 bg-amber-500/10 text-amber-300'
  return (
    <Badge variant="outline" className={cn('h-5 rounded px-1.5 text-[11px]', style)}>
      {value === 'known_failing' ? 'known failing' : value}
    </Badge>
  )
}

export function ChecksCard({ evidence }: { evidence: Evidence | undefined }) {
  const checks = evidence?.checks ?? []
  const tc = evidence?.test_count ?? { base: null, latest: null }
  const metrics = evidence?.metrics ?? []
  const meta =
    checks.length > 0
      ? `${checks.filter((c) => c.latest === 'pass' || (c.latest === null && c.base === 'pass')).length}/${checks.length} passing`
      : undefined
  return (
    <SectionCard title="Checks" meta={meta}>
      {checks.length === 0 ? (
        <p className="px-4 py-6 text-muted-foreground">No verify results yet.</p>
      ) : (
        <Table className="text-[13px]">
          <TableHeader>
            <TableRow className="hover:bg-transparent">
              <TableHead className="h-8 pl-4 text-xs font-medium text-muted-foreground">Check</TableHead>
              <TableHead className="h-8 text-xs font-medium text-muted-foreground">Kind</TableHead>
              <TableHead className="h-8 text-xs font-medium text-muted-foreground">Baseline</TableHead>
              <TableHead className="h-8 pr-4 text-xs font-medium text-muted-foreground">Latest</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {checks.map((c) => (
              <TableRow key={c.id}>
                <TableCell className="h-9 pl-4 font-mono text-xs">{c.id}</TableCell>
                <TableCell className="text-xs text-muted-foreground">{c.kind ?? '–'}</TableCell>
                <TableCell>
                  <Result value={c.base} />
                </TableCell>
                <TableCell className="pr-4">
                  <Result value={c.latest} />
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      )}
      {(tc.base != null || tc.latest != null || metrics.length > 0) && (
        <div className="flex flex-wrap items-center gap-x-8 gap-y-3 border-t border-border px-4 py-3 text-xs text-muted-foreground">
          {(tc.base != null || tc.latest != null) && (
            <span className="tabular-nums">
              Tests: <span className="text-foreground">{tc.base ?? '–'}</span> at baseline →{' '}
              <span className="text-foreground">{tc.latest ?? '–'}</span> latest
            </span>
          )}
          {metrics.map((m) => {
            const last = [...m.by_round].reverse().find((p) => typeof p.median === 'number')
            return (
              <span key={m.id} className="flex items-center gap-2">
                <span className="font-mono text-foreground">{m.id}</span>
                <Sparkline metric={m} />
                <span className="tabular-nums">
                  {last ? last.median : '–'}
                  {typeof m.target === 'number' && <span className="text-amber-300"> / target {m.target}</span>}
                </span>
              </span>
            )
          })}
        </div>
      )}
    </SectionCard>
  )
}
