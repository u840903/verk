import { ChevronRight, WifiOff } from 'lucide-react'
import { ago } from '@/lib/format'

export interface Crumb {
  label: string
  href?: string
}

export function TopBar({
  crumbs,
  lastOk,
  down,
  now,
}: {
  crumbs: Crumb[]
  lastOk: number | null
  down: boolean
  now: number
}) {
  return (
    <header className="sticky top-0 z-30 border-b border-border bg-background/85 backdrop-blur supports-[backdrop-filter]:bg-background/70">
      <div className="mx-auto flex h-12 max-w-[1280px] items-center gap-3 px-6">
        <a href="#/" className="flex items-center gap-2 rounded-sm font-semibold tracking-tight text-foreground outline-none focus-visible:ring-2 focus-visible:ring-ring/60">
          <span className="flex size-5 items-center justify-center rounded-[5px] bg-blue-500 text-[11px] font-bold text-white">v</span>
          <span>verk live</span>
        </a>
        <nav aria-label="Breadcrumb" className="flex min-w-0 items-center gap-1 text-muted-foreground">
          {crumbs.map((c, i) => (
            <span key={i} className="flex min-w-0 items-center gap-1">
              <ChevronRight className="size-3.5 shrink-0 text-neutral-600" aria-hidden />
              {c.href ? (
                <a href={c.href} className="truncate rounded-sm hover:text-foreground">
                  {c.label}
                </a>
              ) : (
                <span className="truncate text-foreground">{c.label}</span>
              )}
            </span>
          ))}
        </nav>
        <div className="ml-auto flex items-center gap-2 text-xs text-muted-foreground tabular-nums">
          {down ? (
            <span className="flex items-center gap-1.5 text-red-400">
              <WifiOff className="size-3.5" aria-hidden /> offline
            </span>
          ) : (
            <span className="flex items-center gap-1.5">
              <span className="size-1.5 rounded-full bg-emerald-500" aria-hidden />
              {lastOk ? `updated ${ago(new Date(lastOk).toISOString(), now)}` : 'connecting…'}
            </span>
          )}
        </div>
      </div>
      {down && (
        <div role="alert" className="border-t border-red-500/30 bg-red-500/10 text-red-300">
          <div className="mx-auto max-w-[1280px] px-6 py-1.5 text-xs">
            Server not responding. Showing the last data received; retrying every 2 s.
          </div>
        </div>
      )}
    </header>
  )
}
