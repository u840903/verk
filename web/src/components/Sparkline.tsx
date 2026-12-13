import type { Evidence } from '@/lib/api'

type Metric = Evidence['metrics'][number]

// A small hand-made SVG: medians per round, and the target as a dashed line.
export function Sparkline({ metric }: { metric: Metric }) {
  const W = 120
  const H = 28
  const pts = metric.by_round.filter((p): p is { round: number; median: number } => typeof p.median === 'number')
  const values = pts.map((p) => p.median)
  if (typeof metric.target === 'number') values.push(metric.target)
  let lo = values.length ? Math.min(...values) : 0
  let hi = values.length ? Math.max(...values) : 1
  if (hi === lo) {
    hi += 1
    lo -= 1
  }
  const y = (v: number) => (H - 4 - ((v - lo) / (hi - lo)) * (H - 8)).toFixed(1)
  const x = (i: number) => (pts.length < 2 ? W / 2 : 4 + (i * (W - 8)) / (pts.length - 1)).toFixed(1)
  const label =
    `${metric.id}: ` +
    pts.map((p) => `round ${p.round} ${p.median}`).join(', ') +
    (typeof metric.target === 'number' ? ` (target ${metric.target})` : '')
  return (
    <svg width={W} height={H} viewBox={`0 0 ${W} ${H}`} role="img" aria-label={label} className="shrink-0">
      {typeof metric.target === 'number' && (
        <line x1={0} x2={W} y1={y(metric.target)} y2={y(metric.target)} className="stroke-amber-400/70" strokeDasharray="3 3" />
      )}
      {pts.length > 1 && (
        <polyline
          points={pts.map((p, i) => `${x(i)},${y(p.median)}`).join(' ')}
          fill="none"
          className="stroke-blue-400"
          strokeWidth={1.5}
          strokeLinejoin="round"
        />
      )}
      {pts.map((p, i) => (
        <circle key={p.round} cx={x(i)} cy={y(p.median)} r={i === pts.length - 1 ? 2.5 : 1.5} className="fill-blue-400" />
      ))}
    </svg>
  )
}
