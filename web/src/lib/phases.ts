import type { Look, RunStatus } from './api'

// Mirrors COLUMNS in scripts/verk_live.py.
export const PHASES = [
  { id: '00', phase: 'preflight', title: 'Preflight' },
  { id: '01', phase: 'brainstorm', title: 'Brainstorm' },
  { id: '02', phase: 'draft', title: 'Draft' },
  { id: '03', phase: 'review', title: 'Review' },
  { id: '04', phase: 'freeze', title: 'Freeze + baseline' },
  { id: '05', phase: 'implement', title: 'Implement' },
  { id: '06', phase: 'pr', title: 'PR' },
] as const

export type StepLook = Look | 'stopped'

export function phaseOfColumn(id: string): string | null {
  return PHASES.find((p) => p.id === id)?.phase ?? null
}

export function columnOfPhase(phase: string | null | undefined): string | null {
  return PHASES.find((p) => p.phase === phase)?.id ?? null
}

export function phaseTitle(phase: string | null | undefined): string {
  if (phase === 'done') return 'Done'
  if (phase === 'stopped') return 'Stopped'
  return PHASES.find((p) => p.phase === phase)?.title ?? (phase || 'Unknown')
}

// Step looks for a dashboard summary, which has no columns: from
// current_column and status.
export function summaryLooks(
  current: string | null | undefined,
  status: RunStatus,
  phase: string | null,
): StepLook[] {
  if (phase === 'done') return PHASES.map(() => 'done')
  const c = current == null ? -1 : PHASES.findIndex((p) => p.id === current)
  if (c < 0) return PHASES.map(() => 'not_reached')
  return PHASES.map((_, i) => {
    if (i < c) return 'done'
    if (i > c) return 'not_reached'
    if (status === 'stalled') return 'failed'
    if (phase === 'stopped') return 'stopped'
    return 'in_progress'
  })
}
