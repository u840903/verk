import { useEffect, useRef, useState } from 'react'

// Types for the live server's JSON API (api 1), scripts/verk_live.py.

export type RunStatus =
  | 'running'
  | 'with_you'
  | 'silent'
  | 'stalled'
  | 'done'
  | 'stopped'
  | 'missing'

export type Look = 'done' | 'in_progress' | 'failed' | 'not_reached' | 'na'

export interface ColumnItem {
  label: string
  value: string
  na: boolean
  href: string | null
  mtime: string | null
}

export interface Column {
  id: string
  title: string
  look: Look
  unattended: boolean
  stopped: boolean
  badge: string | null
  items: ColumnItem[]
}

export interface Stall {
  reason: string
  detail: string
  question: string
  choices: string[]
  rounds_run: number | null
  failing: { id: string; first_error_line: string }[]
}

export interface Decision {
  n: number | null
  question?: string
  chosen?: string
  source?: string
  why?: string
  evidence?: { title: string; url: string }[]
  raw?: string
}

export type CheckResult = 'pass' | 'fail' | 'known_failing' | null

export interface Evidence {
  checks: { id: string; kind: string | null; base: CheckResult; latest: CheckResult }[]
  test_count: { base: number | null; latest: number | null }
  metrics: {
    id: string
    target: number | null
    by_round: { round: number; median: number | null }[]
  }[]
}

export interface RunEvent {
  ts?: string
  kind: string
  summary?: string
  [key: string]: unknown
}

export type AgentState = 'running' | 'waiting' | 'done'

export interface Agent {
  key: string
  agent_type: string | null
  description: string | null
  prompt: string | null
  phase: string | null
  parent_type: string | null
  state: AgentState
  started_at: string | null
  finished_at: string | null
  result: string | null
  result_source: 'file' | 'answer' | null
  result_file: string | null
  excerpt: boolean
  uncertain: boolean
  children: { started: number; done: number }
}

export interface RunSummary {
  api: number
  id: string
  repo: string
  repo_name: string
  slug: string | null
  run_id: string | null
  phase: string | null
  status: RunStatus
  kind: string | null
  mode: string | null
  round: number | null
  round_cap: number | null
  repeat_count: number | null
  started_at: string | null
  updated_at: string | null
  finished_at: string | null
  last_activity: string | null
  pr_url: string | null
  evaluation: boolean
  errors: { file: string; message: string }[]
  open_agents: number
  open_verify: number
  stall: Stall | null
  where: string
  current_column?: string | null
}

export interface RunDetail extends RunSummary {
  columns: Column[]
  decisions: Decision[]
  evidence: Evidence
  events: RunEvent[]
  // Older servers (in older containers) send no agents field.
  agents?: { items: Agent[]; truncated: boolean }
}

export interface RunsPayload {
  api: number
  runs: RunSummary[]
  containers: { name: string; state: 'ok' | 'no_port' | 'unreachable' }[]
}

export const POLL_MS = 2000

export interface Poll<T> {
  data: T | null
  notFound: boolean
  down: boolean
  lastOk: number | null
}

// Fetch url every 2 s with If-None-Match; keep the last body on 304; stop
// while the tab is hidden and poll at once when it is shown again.
export function usePoll<T>(url: string): Poll<T> {
  const [poll, setPoll] = useState<Poll<T>>({ data: null, notFound: false, down: false, lastOk: null })
  const etag = useRef<string | null>(null)

  useEffect(() => {
    let alive = true
    let timer: number | undefined
    let inFlight = false
    etag.current = null
    setPoll({ data: null, notFound: false, down: false, lastOk: null })

    const schedule = () => {
      window.clearTimeout(timer)
      if (alive && document.visibilityState === 'visible') {
        timer = window.setTimeout(run, POLL_MS)
      }
    }

    async function run() {
      if (!alive || inFlight) return
      inFlight = true
      try {
        const headers: Record<string, string> = {}
        if (etag.current) headers['If-None-Match'] = etag.current
        const resp = await fetch(url, { headers, cache: 'no-store' })
        if (!alive) return
        if (resp.status === 304) {
          setPoll((p) => ({ ...p, down: false, lastOk: Date.now() }))
        } else if (resp.status === 404) {
          etag.current = null
          setPoll({ data: null, notFound: true, down: false, lastOk: Date.now() })
        } else if (resp.ok) {
          const body = (await resp.json()) as T
          if (!alive) return
          etag.current = resp.headers.get('ETag')
          setPoll({ data: body, notFound: false, down: false, lastOk: Date.now() })
        } else {
          throw new Error(`HTTP ${resp.status}`)
        }
      } catch {
        if (alive) setPoll((p) => ({ ...p, down: true }))
      } finally {
        inFlight = false
        schedule()
      }
    }

    const onVisible = () => {
      if (document.visibilityState === 'visible') {
        window.clearTimeout(timer)
        void run()
      } else {
        window.clearTimeout(timer)
      }
    }

    document.addEventListener('visibilitychange', onVisible)
    void run()
    return () => {
      alive = false
      window.clearTimeout(timer)
      document.removeEventListener('visibilitychange', onVisible)
    }
  }, [url])

  return poll
}
