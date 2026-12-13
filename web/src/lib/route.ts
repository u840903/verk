import { useEffect, useState } from 'react'

export type Route =
  | { view: 'dashboard' }
  | { view: 'run'; id: string; agent: string | null }

export function parseHash(hash: string): Route {
  const m = /^#\/run\/([^/]+)(?:\/agent\/([^/]+))?\/?$/.exec(hash)
  if (!m) return { view: 'dashboard' }
  try {
    return {
      view: 'run',
      id: decodeURIComponent(m[1]),
      agent: m[2] ? decodeURIComponent(m[2]) : null,
    }
  } catch {
    return { view: 'dashboard' }
  }
}

export function runHref(id: string, agent?: string | null): string {
  const base = `#/run/${encodeURIComponent(id)}`
  return agent ? `${base}/agent/${encodeURIComponent(agent)}` : base
}

// #/ is the dashboard, #/run/<id> a run, #/run/<id>/agent/<key> a run with
// that agent selected. Anything else is the dashboard.
export function useHashRoute(): Route {
  const [route, setRoute] = useState<Route>(() => parseHash(window.location.hash))
  useEffect(() => {
    const onChange = () => setRoute(parseHash(window.location.hash))
    window.addEventListener('hashchange', onChange)
    return () => window.removeEventListener('hashchange', onChange)
  }, [])
  return route
}
