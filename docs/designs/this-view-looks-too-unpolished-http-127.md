# Rebuild the verk live view on React, Tailwind and shadcn/ui, with an agent list

*   **Author:** Jan K. Griffioen-Järfalk
*   **Status:** Proposed
*   **Date:** 2026-12-13

--------------------------------------------------------------------------------

## Overview

verk's live view (`/verk:live`) is a read-only web page on the user's machine
that shows every verk run. The slash command runs `verk.py live`, which starts
the HTTP server in `scripts/verk_live.py` on `127.0.0.1:7319`. Today the page
is one hand-written file, `scripts/live/index.html` (553 lines of inline CSS
and ES5 JavaScript). The owner finds it unpolished: "doesn't look like a tool
I would want to use".

This design rebuilds the whole page (dashboard and run page) as a React +
TypeScript app built with Vite, styled with Tailwind CSS, using shadcn/ui
components. It is dark only. The look is modelled on Linear: dense rows (44
px), 13 px text, one accent colour, and flat navigation with no menus inside
menus. The source lives in a new `web/` folder. Vite writes the built page
into `scripts/live/`, and that output is committed, because users install the
plugin from the repo contents and may not have Node. The Python server learns
to serve the built files under `/assets/`.

The run page also gets a new **agent list**: for each phase, every subagent
that verk or EGM started, whether it is running, waiting or done, and its
result once it is done. The server builds this list in Python from the event
log, so it can be tested without Node.

This design replaces the "Page" section of the earlier live view design
([build-the-live-view-described-in-users-u.md](build-the-live-view-described-in-users-u.md),
which said "no external assets, no build step and no framework") and the
static-page half of its decision D16 ("Where does the server code live?").
The server module, the JSON API and the hooks from that design stay. Only the
changes listed here are made to them. Decisions D1 to D10 of this design are
in [this-view-looks-too-unpolished-http-127.decisions.md](this-view-looks-too-unpolished-http-127.decisions.md).

### Terms

*   **Run phases**, in order: preflight, brainstorm, draft, review, freeze,
    implement, pr (then done or stopped). The page shows them as 7 steps,
    `00` to `06` (`COLUMNS` in `verk_live.py`). Steps 02 to 06 run
    unattended. The run statuses (`running`, `with_you`, `silent`,
    `stalled`, `done`, `stopped`, `missing`) and their rules are in the
    earlier design's "Status rules"; this design does not change them.
*   **EGM** is a separate Claude Code plugin that verk uses to brainstorm,
    draft and review the design. Its **reviewers** are subagents of types
    `egm:egm-<lens>` (for example `egm:egm-zoom-out`), each reviewing from
    one angle. Its **synthesizer** (`egm:egm-synthesizer`) is a subagent
    that starts several reviewers and merges their findings. In brainstorm
    the synthesizer starts 7 reviewers; in draft and review, verk's main
    session usually starts the reviewers itself.
*   **Hook events.** verk's hooks write `agent_started` (from PreToolUse on
    the Agent tool: `agent_type`, `description`, `prompt`, and
    `parent_type`, which is the type of the subagent that made the call, or
    null for the main session) and `agent_finished` (from SubagentStop:
    `agent_type`, `agent_id`, and `answer`, the agent's last message cut to
    800 characters). Starts carry no agent id, so a start can only be
    matched to a finish by type and order.

## The Problem

*   The page shows one fixed 7-column grid, 11-12 px grey text, glyph-only
    event rows, and no visual hierarchy. The owner does not want to use it.
*   The page has no component library; each widget is hand-written. The
    owner wants the shadcn/ui ecosystem, so components can be added later
    with the shadcn CLI.
*   The owner wants to see what agents are doing. When brainstorm starts 7
    reviewers, the page today shows them only as rows in a 100-event ticker.
    The data behind that also has faults seen in real runs:
    *   Claude Code's own helper agents log `agent_finished` events with an
        empty `agent_type` and no matching start (this repo's
        `.verk/events.jsonl`, lines 15 and 17). Their answers are private
        conversation text. This design calls these **phantom finishes**.
    *   A synthesizer that runs its reviewers in the background logs
        `agent_finished` every time it pauses (a run of verk on another repo
        of the owner's, `5293300b6db1`, logged eight in two minutes, and
        this repo's log shows the same at lines 27 to 47). Today only the
        first one closes its start, so the synthesizer looks done while its
        reviewers still run, and the later finishes can close other starts.
    *   Reviewers started in the background finish with `answer: null`
        (both runs above, including reviewers verk's main session started),
        so there is no result to show.

## Goals

*   **G1. Real frontend project.** `web/` is a Vite + React + TypeScript +
    Tailwind CSS + shadcn/ui project. `npm ci && npm run build` in `web/`
    rebuilds `scripts/live/` (an `index.html`, hashed files under
    `assets/`, and `build.json`). `npx shadcn@latest add <component>` works
    in `web/`.
*   **G2. Works without Node.** A user who installs the plugin gets the
    built page from the repo. The server serves it with no build step.
*   **G3. Safe asset serving.** The server serves only files directly inside
    `scripts/live/assets/` whose names match a fixed pattern, with explicit
    content types. The CSP becomes stricter: `script-src 'self'` without
    `'unsafe-inline'`.
*   **G4. Drift guard.** A Python test (no Node) checks that
    `scripts/live/build.json` matches a hash of the `web/` source files, so a
    source change committed without a rebuild fails the tests.
*   **G5. Dashboard redesign.** A dense list of runs, grouped as Needs
    attention, Active and Finished, with a top bar, no sidebar and no nested
    menus.
*   **G6. Run page redesign.** Top to bottom: header, stall callout, phase
    stepper, a two-pane agent area (list on the left, the selected agent's
    details and result on the right), then Checks, Decisions and Activity
    sections. The content is the same as today plus the agent list.
*   **G7. Agent list.** The run snapshot gains an `agents` field, built in
    Python by one pairing pass that the run status and the Activity list
    share. Phantom finishes are dropped. Repeated finishes from one
    `agent_id` merge into one entry. An agent that started others (by
    `parent_type`) is `waiting` while they run and until it finishes after
    them. A reviewer's result comes from the result file written for it,
    otherwise from its recorded answer.
*   **G8. Dark only**, with WCAG AA contrast for text, and every status
    shown as a word or icon as well as a colour.

## Non-Goals

*   No new hooks (no PostToolUse or SubagentStart) and no capture of raw
    hook payloads. The agent list is built from today's events. The owner
    chose to ship a flat list per phase now and an exact parent/child tree
    later.
*   No graph canvas (react-flow or similar). The agent list is a list.
*   No keyboard navigation and no command palette; the owner deferred them.
*   No light theme and no theme toggle.
*   No change to the JSON API version (`api` stays 1), the run index, the
    state file, or how runs in verk's containers are found and proxied.
*   No reading of agent transcripts (`agent_transcript_path`).
*   No router, data-fetching or state library in the frontend.

## Open Questions

*   None.

## Critical User Journeys (CUJs)

### CUJ 1: See every run at a glance

*   **Given**: two local runs, one stalled and one in its implement phase,
    and the live server running.
*   **When**: the user opens `http://127.0.0.1:7319/`.
*   **Then**: within 2 s the page lists the stalled run under "Needs
    attention" and the other under "Active". Each row shows a status icon
    and word, `repo / slug`, a labelled phase stepper, the number of running
    agents, the last activity time ("3m ago") and the PR link if there is
    one. Clicking a row opens `#/run/<id>`.

### CUJ 2: Watch brainstorm's reviewers work

*   **Given**: a run in brainstorm whose synthesizer has started 7 reviewers
    in the background.
*   **When**: the user opens the run page.
*   **Then**: the phase stepper shows Brainstorm as current. The agent list
    for Brainstorm shows the synthesizer as "waiting" with "7 started, 3
    done", and the 7 reviewers each as "running" or "done" with elapsed
    time. As reviewers finish, their rows change within 2 s of the next
    poll, with no reload. The synthesizer stays "waiting" after the last
    reviewer finishes, until it logs a finish of its own after that.

### CUJ 3: Read an agent's result

*   **Given**: a reviewer has finished.
*   **When**: the user clicks its row.
*   **Then**: the right pane shows its type, description, start and finish
    times, the start of its prompt, and its result: the text of its result
    file, marked "from `.verk/egm/reviewers/<file>`", or else its recorded
    answer, marked "excerpt" when it was cut at 800 characters. If neither
    exists it says "No result recorded".

### CUJ 4: Answer a stall

*   **Given**: a run stalled with reason `repeat`.
*   **When**: the user opens the run page.
*   **Then**: a red callout at the top shows the question, the failing check
    ids with their first error lines, and the choices to answer in the
    Claude session.

### CUJ 5: Install without Node

*   **Given**: a machine with Python 3 and no Node.
*   **When**: the user installs the plugin and runs `/verk:live`.
*   **Then**: the page loads with all styles and scripts; the browser console
    shows no CSP errors.

## Technical Plan (Architecture)

### Layout and build

```text
web/                         (source, contributors only; needs Node 22)
  package.json  package-lock.json  vite.config.ts  tsconfig*.json
  components.json            (shadcn CLI config)
  index.html                 (Vite entry; <html class="dark">, title "verk live", no favicon)
  src/
    main.tsx  App.tsx  index.css (Tailwind + theme tokens)
    lib/  (api.ts, route.ts, phases.ts, format.ts, utils.ts)
    components/ui/           (shadcn components, vendored)
    components/              (app components)
    pages/  Dashboard.tsx  Run.tsx
        |
        |  npm run build  =  tsc -b && vite build && python3 ../scripts/verk.py live stamp
        v
scripts/live/                (committed; served by verk_live.py)
  index.html
  assets/index-<hash>.js  index-<hash>.css  <font>-<hash>.woff2
  build.json                 {"source_sha256": "...", "files": ["assets/...", ...]}
```

Vite settings: `root` is `web/`, `build.outDir` is `../scripts/live`,
`build.emptyOutDir` true, `base` `/`, `build.assetsInlineLimit` 0 (the CSP
blocks `data:` fonts), `build.sourcemap` false,
`build.modulePreload.polyfill` false, and no dynamic `import()` (a tab left
open across a rebuild must never ask for a deleted chunk). `web/` has no
`public/` folder, because the server serves nothing outside `/assets/`. The
dev server proxies `/api` to `http://127.0.0.1:7319`, so contributors run
`verk.py live` and `npm run dev` side by side.

### Stack (D4)

shadcn/ui on Base UI primitives (the CLI default; `npx shadcn@latest init
-t vite`), Tailwind CSS 4.3 through `@tailwindcss/vite` with CSS-first
config (`components.json` `tailwind.config` blank, `cssVariables` true,
base colour `neutral`), Vite 8.4, React 19.3, TypeScript at the version the
Vite react-ts template pins (D9), lucide-react, and
`@fontsource-variable/inter` (its default CSS entry) as `--font-sans`. Node
22 for contributors (`engines: ">=22.12"`), matching the container. The
alternatives (Radix primitives, Tailwind v3) are weighed in D4.

### Drift stamp

`verk_live.py` gets `source_hash(web_dir)` and `write_stamp()`, reached as
`python3 scripts/verk.py live stamp` (a new `stamp` choice next to `stop`).
The hash is SHA-256 over the sorted list of source files: for each, the path
relative to `web/` with `/` separators, a NUL byte, the file's bytes with
CRLF changed to LF, and a NUL byte. The source files are every file under
`web/src/`, plus `web/index.html`, `web/package.json`,
`web/package-lock.json`, `web/vite.config.ts`, `web/components.json` and
`web/tsconfig*.json`. Any path with a part starting with `.` (such as
`.DS_Store`) or named `node_modules` is skipped, so untracked editor files
don't change the hash. `files` lists every file under
`scripts/live/assets/`, sorted. Build and test call the same Python
function, so a mismatch can only mean the source changed after the last
build.

### Server changes (`scripts/verk_live.py`)

```text
GET /                    -> scripts/live/index.html (unchanged)
GET /assets/<name>       -> scripts/live/assets/<name>
                            name must match ^[A-Za-z0-9._-]+\.(js|css|woff2|svg)$
                            (checked on the raw path and after unquoting; no '/', no '..')
                            resolved path's parent must equal ASSETS.resolve(), must be a file
                            content type from ASSET_TYPES; read per request
                            anything else -> existing JSON 404
GET /api/...             -> unchanged, except the run payload gains "agents"
HEAD and other methods   -> 405 as today (assets included)
```

Content types (`ASSET_TYPES`): `.js` `text/javascript; charset=utf-8`,
`.css` `text/css; charset=utf-8`, `.woff2` `font/woff2`, `.svg`
`image/svg+xml`. Every reply keeps `Cache-Control: no-store` and the other
headers.

The CSP becomes exactly:

```text
default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; font-src 'self'; connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'
```

`style-src` keeps `'unsafe-inline'` (D5): the app wraps its root in Base
UI's `<CSPProvider disableStyleElements>` and hides native scrollbars on the
ScrollArea viewport with a CSS rule, which stops Base UI's own `<style>`
elements, but whether other libraries inject styles is not verified.

### One pairing pass (`agent_pairs()` in `verk_live.py`)

`agent_pairs(events)` replaces the pairing inside `open_items()`. Walking
events oldest first:

1.  **Drop phantoms.** An `agent_finished` whose `agent_type` is missing or
    empty is ignored. The hook also stops writing them.
2.  **Phase.** Track the phase from `phase` events (`run_started` means
    `preflight`). Each start takes the phase in effect at its time. A phase
    that is not one of the 7 (`done`, `stopped`) keeps the previous one.
3.  **Merge.** A finish whose `agent_id` is a non-empty string equal to the
    `agent_id` of an entry already closed updates that entry: its latest
    finish time, and its answer when the new answer is non-null.
4.  **Pair.** Any other finish closes the oldest open start of the same
    `agent_type` and stores its `agent_id` on the entry. The entry is
    `uncertain` when more than one start of that type was open.

It returns the entries (start event, phase, finishes, agent_id, uncertain)
in start order. `open_items()` keeps its return shape, built from these
entries, so `status()` and `ticker()` use the same pairing. An entry counts
as open (for `status()`'s silent threshold, `open_agents` and the ticker's
`open` flag) when its state below is `running` or `waiting`. The ticker
still lists the raw events but skips phantom finishes.

### Agent list (`agent_list()` in `verk_live.py`)

`agent_list(entries, egm_dir)` turns the entries into the `agents` field;
`snapshot()` passes `repo / ".verk" / "egm"`.

1.  **Window.** An entry's window runs from its start to the next start of
    the same `agent_type` (or the end of the log).
2.  **Children.** Its children are starts whose `parent_type` equals its
    `agent_type`, inside its window. `children.started` counts them;
    `children.done` counts those whose state is `done`.
3.  **State.** `running`: no finish yet. `waiting`: finished, and either a
    child is not `done`, or the entry's latest finish is earlier than its
    last child's finish (it will wake to merge their results). `done`:
    otherwise.
4.  **Result file.** Only for `agent_type` matching `^egm:egm-[a-z0-9-]+$`.
    The server lists `egm_dir/reviewers/` (never builds a path from event
    data) and keeps names matching
    `^(brainstorm|draft|review)-(egm-[a-z0-9-]+)-\d+(?:-\d+)?\.md$` whose
    phase and reviewer equal the entry's phase and `agent_type` without
    `egm:`, that are regular files and not symlinks, and whose modification
    time lies in the entry's window. The earliest such file is used. It is
    read up to 64 KB, redacted with `verk.redact`, and cut to 4000
    characters.
5.  **Result.** The file text if a file was found (`result_source:
    "file"`, `result_file` its name). Otherwise the last non-null answer
    (`result_source: "answer"`, `excerpt: true` when it ends with "…").
    Otherwise null. For a synthesizer, the last answer may be an interim
    status line; the page labels answers "last message".
6.  **Key.** `key` is the first 10 hex digits of SHA-1 over the start's
    `ts`, `agent_type` and its ordinal among starts with the same `ts` and
    type, so it stays the same when the log rotates.
7.  **Cap.** At most 300 entries, newest kept; `truncated` says if any were
    cut. `open_agents` is counted before the cap.

Output, added only to the run payload (`/api/runs/<id>`). The dashboard
path (`/api/runs`) skips `agent_list()` and its file reads; it needs only
`open_agents`, which comes from the pairing pass.

```json
{"items": [{"key": "3f9a0c11b2", "agent_type": "egm:egm-zoom-out", "description": "...",
            "prompt": "...", "phase": "brainstorm", "parent_type": "egm:egm-synthesizer",
            "state": "done", "started_at": "...", "finished_at": "...",
            "result": "...", "result_source": "file", "result_file": "brainstorm-egm-zoom-out-1.md",
            "excerpt": false, "uncertain": false, "children": {"started": 0, "done": 0}}],
 "truncated": false}
```

Older servers (in older containers) send no `agents` field. The page then
shows "Agent list unavailable: this run is served by an older verk."

### Reviewer result files (`skills/verk/SKILL.md` step 3)

Step 3 gains item 6. Whoever dispatches EGM reviewers saves each reviewer's
returned findings, unchanged, to
`.verk/egm/reviewers/<phase>-<reviewer>-<n>.md`:

*   `<phase>` is verk's phase: `brainstorm`, `draft` or `review`.
*   `<reviewer>` is the registered type without `egm:`, for example
    `egm-zoom-out`.
*   `<n>` is EGM's stage number (5 to 9) in draft and review, and `1` in
    brainstorm.
*   If the name exists, add `-2`, `-3` and so on. Files are never
    overwritten.

In brainstorm, verk's task text tells the synthesizer to do this. When
verk's main session dispatches reviewers (draft and review stages), it does
it itself. Example: `review-egm-zoom-out-8.md`.

### Frontend

*   **Data.** `lib/api.ts` holds TypeScript types for `/api/runs` and
    `/api/runs/<id>` and a `usePoll(url)` hook: fetch every 2 s with
    `If-None-Match`, keep the last body on 304, show the "server not
    responding" banner after a network error, stop polling when the tab is
    hidden and poll at once when it is shown again.
*   **Phases.** `lib/phases.ts` mirrors `COLUMNS`: `00` preflight
    "Preflight", `01` brainstorm "Brainstorm", `02` draft "Draft", `03`
    review "Review", `04` freeze "Freeze + baseline", `05` implement
    "Implement", `06` pr "PR". The run page maps column ids to phases with
    it to filter agents. On the dashboard, where summaries have no
    `columns`, step looks come from `current_column` (`c`) and `status`:
    steps before `c` done; step `c` failed when `status` is `stalled`,
    stopped when `phase` is `stopped`, otherwise in progress; steps after
    `c` not reached; all done when `phase` is `done`; all not reached when
    `c` is null.
*   **Routing.** `lib/route.ts`: a `useHashRoute()` hook. `#/` is the
    dashboard, `#/run/<id>` the run page, `#/run/<id>/agent/<key>` the run
    page with that agent selected. Unknown hashes go to the dashboard.
*   **Safety.** All text is rendered as React text. No file under
    `web/src` contains `dangerouslySetInnerHTML` or `innerHTML` (a Python
    test checks). Links use the server's `safe_href` output only; the
    client also checks `http:`/`https:`.
*   **Shell.** A 48 px top bar: "verk live" wordmark, breadcrumb
    (`Runs / repo / slug`), "updated 2s ago" on the right, and the banner
    under it when the server is down. Content max width 1280 px.
*   **Dashboard.** Three groups with counts: Needs attention (stalled,
    silent), Active (running, with_you), Finished (done, stopped, missing;
    runs whose `last_activity` is within 72 h are shown, "Show N older"
    expands the rest). Each row is 44 px: status icon and word,
    `repo_name / slug`, a 7-dot labelled phase stepper, "N agents" when
    `open_agents` > 0, round `n/cap` in implement, last activity, PR link,
    and the container name when `where` is not `local`. Footer: one line of
    container status when there are containers. Empty state: "No verk runs
    yet. Start one with /verk."
*   **Run page.**
    1.  Header: status badge, `repo_name / slug`, phase, round `n/cap`,
        mode, started and last activity, PR link button, evaluation badge.
        Errors from the snapshot are listed in a warning callout.
    2.  Stall callout when `stall` is set (red): question, failing checks
        with first error lines, the choices as non-clickable badges, and
        "Answer in the Claude session".
    3.  Phase stepper: the 7 steps with done, current, failed, not reached
        and not applicable looks from `columns[i].look`; steps 02 to 06 are
        marked "unattended" with a bracket label. Clicking a step selects it
        (default: the current one). Under the stepper, the selected step's
        `columns[i].items` as a compact key/value row.
    4.  Agent area for the selected step: left pane (about 40%), a list of
        that phase's agents with a state icon and word, type (without
        `egm:`), description, elapsed or duration, "via synthesizer" when
        `parent_type` is set, "7 started, 3 done" when it has children, and
        a "?" tooltip when `uncertain`. Right pane: the selected agent's
        details and result (CUJ 3), in a scroll area, text in a monospace
        `pre-wrap` block. Empty: "No agents in this phase."
    5.  Checks: a table of `evidence.checks` (id, kind, base, latest) with
        pass/fail badges, test counts, and a sparkline per metric (kept as
        a small hand-made SVG).
    6.  Decisions: rows with D number, question, chosen and source badge;
        a row expands (Collapsible) to show why and evidence links.
    7.  Activity: the event list with an icon and label per kind and
        relative time. Agent rows are one line and link to the agent.

    Sections 5 to 7 are Collapsible cards, open by default. There are no
    tabs.
*   **Look.** shadcn's dark tokens on the `neutral` base, blue (Tailwind
    `blue-500`) as the one accent for running and selection, amber for
    silent and evaluation, red for stalled and failed, green for done and
    pass. 13 px base text, 12 px secondary, tabular numbers for times and
    counts. Icons from lucide-react.

## Alternatives Considered

### Alternative A: Tailwind only, keep the single plain-JS file

*   **Pros**: no React, no build output to commit, the page stays one file.
*   **Cons**: no shadcn components; tooltips, collapsibles, scroll areas and
    the two-pane agent area would each be hand-written and untyped, and
    `shadcn add` could never be used.
*   **Reason for Rejection**: the owner asked for the shadcn/ui component
    ecosystem, which needs React; hand-writing each widget is the cost this
    design exists to remove.

### Alternative B: Build the page at install or start time

*   **Pros**: no committed build output, no drift.
*   **Cons**: needs Node on every user's machine and a network for npm.
*   **Reason for Rejection**: users install the plugin from the repo and may
    have only Python.

### Alternative C: Exact agent tree from new hooks

*   **Pros**: exact parent/child links and done-ness.
*   **Cons**: needs a capture of real hook payloads first, to learn which
    ids PreToolUse, PostToolUse and SubagentStart carry; that is unknown
    work, and it reverses the earlier design's decision D24 (pair by type,
    no PostToolUse hook).
*   **Reason for Rejection**: the flat list per phase shows what the owner
    asked for with today's events; the tree is deferred.

### Alternative D: Graph canvas (react-flow)

*   **Pros**: shows parent/child links as drawn edges.
*   **Cons**: about 150 KB more JavaScript, a layout engine, and nodes with
    no room for multi-paragraph results.
*   **Reason for Rejection**: a list with a detail pane shows the same facts
    and the results.

### Alternative E: Results from agent transcripts

*   **Pros**: always has the full answer.
*   **Cons**: undocumented format; transcripts hold the whole conversation,
    including secrets.
*   **Reason for Rejection**: kept out, as in the earlier design's
    Alternative C.

### Alternative F: Fixed asset names (`app.js`, `app.css`)

*   **Pros**: the server could allowlist two exact paths.
*   **Cons**: departs from Vite defaults; a cached old file could pair with
    a new page.
*   **Reason for Rejection**: the `/assets/` route needs only one name
    pattern and one parent-directory check, and keeps Vite's defaults.

--------------------------------------------------------------------------------

## Risks & Mitigations

*   **Committed bundle hides what ships.** The minified bundle comes from an
    npm dependency tree, and a compromised package would ship to every
    user's browser. Mitigation: the lockfile is committed and `npm ci`
    installs exactly it; `web-build-fresh` rebuilds from source and diffs
    the result against the committed output; assets are marked
    `linguist-generated` but their diffs stay visible.
*   **Builds must be reproducible.** `web-build-fresh` assumes the same
    lockfile gives byte-identical output. A contributor on another platform
    whose build differs rebuilds and commits; the lockfile must include the
    platform packages (`npm ci` on Linux from a macOS lockfile can miss
    optional native packages; if so, regenerate the lockfile with
    `npm install` and commit it).
*   **Rebuild conflicts.** Two branches that both rebuild always conflict in
    `scripts/live/`. Mitigation: resolve by rebuilding after merging the
    source (documented in README Development).
*   **Reviewer result files depend on instructions.** The synthesizer, or
    verk's main session, may not write them. Then the agent shows its
    recorded answer, or "No result recorded". Writing them costs output
    tokens (each reviewer's findings are written out once more).
*   **Heuristic pairing.** Pairing by type and order can attach a finish to
    the wrong start when two agents of one type run at once; such entries
    are marked `uncertain`, as today.
*   **Bundle size.** Not enforced by a check; Vite prints gzip sizes on
    every build.

## Non-Functional Requirements

*   **Security.** Loopback Host check, `no-store`, `nosniff`, `no-referrer`
    and the CSP apply to assets too. The asset route serves only files
    directly in `scripts/live/assets/` (name pattern and parent check,
    covered by `AssetRouteTest`). Reviewer files are found by listing a
    directory, never by joining event data into a path, and their text is
    redacted like event text. No inline scripts.
*   **Size.** About 100 to 150 KB of gzipped JS is expected.
*   **Performance.** `agent_pairs()` is linear in events; the event log
    rotates at 1 MB (`EVENTS_ROTATE_BYTES`), keeping one old file. Reviewer
    files are listed and read only for the run payload.
*   **Rollout.** Plugin version 0.6.0, so `start()`, which reuses a running
    server only when its version matches, replaces a 0.5.0 server. Older
    container servers keep working; the page handles a missing `agents`
    field.

--------------------------------------------------------------------------------

## Additional Resources

*   [build-the-live-view-described-in-users-u.md](build-the-live-view-described-in-users-u.md)
    and its [decisions file](build-the-live-view-described-in-users-u.decisions.md):
    the live view's server, API, hooks, status rules, D16 and D24.
*   [this-view-looks-too-unpolished-http-127.decisions.md](this-view-looks-too-unpolished-http-127.decisions.md):
    this design's decisions D1 to D10.
*   [verk.md](verk.md): verk's design, phases and plugin layout.

## Future Improvements

*   Exact agent trees from new hooks (Alternative C).
*   Keyboard navigation and a command palette.
*   API fixtures shared between Python tests and TypeScript types.

--------------------------------------------------------------------------------

## Detailed Implementation Plan

### Phases

1.  **Server and tests.** Items 3, 4, 5 (all but the page and asset tests)
    and 6. Checkpoint: `python3 -m unittest discover -s tests` passes.
2.  **Frontend and build output.** Items 1, 2 and 8, then the page and
    asset tests of item 5. Checkpoint: `cd web && npm ci && npm run build`
    succeeds, the full test suite passes, and the `live-server` check
    passes.
3.  **Skill, docs and version.** Items 7, 9 and 10. Checkpoint: every check
    in the Verification Plan passes.

### Target Files to Create/Modify

#### 1. `web/` (Create)

*   **Type / Scope**: frontend project.
*   **Proposed Changes**:
    *   Create with `npm create vite@latest web -- --template react-ts`,
        then `npx shadcn@latest init -t vite` in `web/`, with the Stack
        section's choices (D4, D9).
    *   From the template, delete `eslint.config.js` (and its eslint
        devDependencies and `lint` script), `README.md`, `public/`,
        `src/App.css`, `src/assets/`, and the favicon `<link>` in
        `index.html`. Keep `web/.gitignore` and `src/vite-env.d.ts`.
    *   `package.json`: scripts `dev` (`vite`), `build` (`tsc -b && vite
        build && python3 ../scripts/verk.py live stamp`), `typecheck`
        (`tsc -b`); `engines` `>=22.12`. Commit `package-lock.json`.
    *   Also create: `vite.config.ts`, `tsconfig.json`, `tsconfig.app.json`,
        `tsconfig.node.json` (as the template makes them), `components.json`,
        `index.html`, `.nvmrc` (`22`), `src/main.tsx`, `src/App.tsx`,
        `src/index.css`, `src/lib/{api,route,phases,format,utils}.ts`,
        `src/components/{TopBar,StatusBadge,PhaseStepper,RunRow,AgentList,AgentDetail,StallCallout,ChecksCard,DecisionsCard,ActivityCard,Sparkline}.tsx`,
        `src/pages/{Dashboard,Run}.tsx`.
    *   `src/components/ui/`: exactly the shadcn components badge, button,
        card, collapsible, scroll-area, separator, table and tooltip, added
        with `npx shadcn@latest add`. Adding another one means running the
        same command and logging it in the decisions file.

#### 2. `scripts/live/index.html`, `scripts/live/assets/*`, `scripts/live/build.json` (Replace / Create)

*   **Type / Scope**: committed build output.
*   **Proposed Changes**: the hand-written page is deleted and replaced by
    the output of `npm run build`. Nothing hand-written stays in
    `scripts/live/`.

#### 3. `scripts/verk_live.py` (Modify)

*   **Type / Scope**: server.
*   **Proposed Changes**:
    *   Constants: `ASSETS = HERE / "live" / "assets"`, `STAMP = HERE /
        "live" / "build.json"`, `WEB = HERE.parent / "web"`, `ASSET_RE`,
        `ASSET_TYPES`, `REVIEWER_FILE_RE`, `AGENTS_MAX = 300`,
        `RESULT_MAX = 4000`, `RESULT_READ_MAX = 65536`, and `CSP` set to
        the exact string in "Server changes".
    *   `asset_path(url_path) -> Path | None` and an `/assets/` branch in
        `do_GET`.
    *   `source_files(web_dir)`, `source_hash(web_dir)` and `write_stamp()`
        ("Drift stamp"); `main(args)` runs `write_stamp()` when
        `args.action == "stamp"` and prints the hash.
    *   `agent_pairs(events)` ("One pairing pass"); `open_items()` rebuilt
        on it with the same return shape; `ticker()` skips phantom
        finishes.
    *   `agent_list(entries, egm_dir)` ("Agent list"). `snapshot(repo, now,
        entry=None, agents=True)` adds `agents` when `agents` is true and
        sets `open_agents` from the pairing pass; `runs_payload()` calls it
        with `agents=False`; `summary()` drops `agents` if present.
    *   Module docstring: the page is a built React app from `web/`.

#### 4. `scripts/verk.py` (Modify)

*   **Type / Scope**: hook and CLI.
*   **Proposed Changes**: `hook_event()` does not log a `SubagentStop`
    whose `agent_type` is missing or empty. The `live` parser's `action`
    choices become `("stop", "stamp")`.

#### 5. `tests/test_live.py` (Modify)

*   **Type / Scope**: unit tests.
*   **Proposed Changes**:
    *   `test_page`: keeps its current assertions and also asserts
        `<title>verk live</title>`, no `<script>` without `src`, no
        `http://` or `https://` in the page, and that the CSP header equals
        the exact string in "Server changes".
    *   `AssetRouteTest`: every `/assets/...` referenced by the page and
        every file in `build.json` returns 200 with its `ASSET_TYPES`
        content type; 404 for `/assets/../verk.py`, `/assets/..%2Fverk.py`,
        `/assets/%2e%2e/verk.py`, `/assets/sub/x.js`, `/assets/x.exe` and
        `/assets/missing.js`, sent with `http.client` so the paths are not
        normalised; 403 with a bad Host.
    *   `BuildStampTest`: `source_hash(WEB)` equals `build.json`'s
        `source_sha256` (failure message: "run `npm ci && npm run build` in
        web/"); `files` equals the files in `scripts/live/assets/`;
        `source_hash` gives the same value for CRLF and LF copies and
        ignores a `.DS_Store` file (using a temporary copy).
    *   `AgentListTest` with event fixtures:
        *   phantom finish dropped, in the list, `open_items()` and the
            ticker;
        *   7 reviewers under a synthesizer that finished before them: the
            synthesizer is `waiting` with children counts while they run,
            still `waiting` after the last one finishes, and `done` after a
            later synthesizer finish;
        *   8 repeated synthesizer finishes with one `agent_id` merge into
            one entry with the last non-null answer, and close no other
            start;
        *   finishes without `agent_id` never merge;
        *   two same-type starts open at once give `uncertain`;
        *   phase assignment across `phase` events, and after `done`;
        *   result file: a file in the window is used and preferred over an
            answer; a file before the start or after the next same-type
            start is not; two runs of one reviewer in one phase each get
            their own file; a symlink and a non-matching name are ignored;
            a token in a file is redacted; text is cut at 4000 characters;
        *   `excerpt` is true for an answer ending in "…";
        *   key stays the same when older events are removed;
        *   cap at 300 with `truncated`, and `open_agents` counted before
            the cap;
        *   `/api/runs` summaries have no `agents`, and `open_agents` equals
            the running and waiting entries.
    *   `NoInnerHtmlTest`: no file under `web/src` contains
        `dangerouslySetInnerHTML` or `innerHTML`.
    *   `HookTest`: a `SubagentStop` with `agent_type: ""` writes no event
        (uses the existing `self.hook` helper).
    *   Existing tests: `SnapshotCardsTest.test_ticker`'s `open_agents == 1`
        must still hold; no other existing test is expected to change.

#### 6. `tests/test_verk.py` (No change)

*   **Type / Scope**: unit tests.
*   **Proposed Changes**: none; the hook test lives in `tests/test_live.py`
    with the other hook tests.

#### 7. `skills/verk/SKILL.md` (Modify)

*   **Type / Scope**: skill instructions.
*   **Proposed Changes**: step 3 gains item 6 with the rule in "Reviewer
    result files": the synthesizer's task text names the files to write,
    and verk writes them itself when it dispatches reviewers.

#### 8. `.gitignore`, `.dockerignore`, `.gitattributes` (Modify / Create)

*   **Type / Scope**: repo hygiene.
*   **Proposed Changes**: ignore `web/node_modules/` and `web/.vite/` in
    both ignore files, so the Dockerfile's `COPY .` does not copy them;
    `.gitattributes` (new): `scripts/live/assets/** linguist-generated` and
    `web/package-lock.json linguist-generated`.

#### 9. `.claude-plugin/plugin.json` (Modify)

*   **Type / Scope**: plugin manifest.
*   **Proposed Changes**: version `0.6.0`.

#### 10. `README.md`, `tests/MANUAL.md`, `docs/designs/verk.md`, `docs/designs/build-the-live-view-described-in-users-u.md` (Modify)

*   **Type / Scope**: docs.
*   **Proposed Changes**: README Development: how to rebuild the page
    (`cd web && npm ci && npm run build`, Node 22, commit source and output
    together, rebuild after merging; users never need Node). MANUAL.md
    step 10: the new dashboard, run page and agent list checks.
    `verk.md` plugin layout: add `web/`, `scripts/live/assets/` and
    `scripts/live/build.json`. The earlier live view design's "Page"
    section gets a note that this design supersedes it.

### Verification Plan

```json
{"checks": [
  {"id": "build", "command": "python3 -m py_compile scripts/verk.py scripts/verk_live.py", "timeout_s": 120,
   "baseline": true},
  {"id": "tests", "command": "python3 -m unittest discover -s tests 2>&1", "timeout_s": 900,
   "baseline": true, "fail_regex": "^(?:FAIL|ERROR): (.+)$", "count_regex": "Ran (\\d+) tests"},
  {"id": "tests-live-new", "command": "out=$(python3 -m unittest -v tests.test_live 2>&1); rc=$?; echo \"$out\" | tail -5; test $rc -eq 0 && for c in AssetRouteTest BuildStampTest AgentListTest NoInnerHtmlTest; do echo \"$out\" | grep -q \"$c\" || { echo \"missing $c\"; exit 1; }; done",
   "timeout_s": 600},
  {"id": "web-build-fresh", "command": "set -e; cd web; npm ci --no-audit --no-fund; npm run typecheck; t=$(mktemp -d); npx vite build --outDir $t/live --emptyOutDir; diff -r $t/live/assets ../scripts/live/assets; diff $t/live/index.html ../scripts/live/index.html",
   "timeout_s": 900},
  {"id": "live-server", "command": "h=$(mktemp -d); VERK_HOME=$h python3 scripts/verk.py live --foreground --port 0 > $h/out 2> $h/err & pid=$!; trap 'kill $pid 2>/dev/null' EXIT; for i in $(seq 100); do grep -q url $h/out 2>/dev/null && break; sleep 0.1; done; url=$(python3 -c 'import json,sys; print(json.loads(open(sys.argv[1]).readline())[\"url\"])' $h/out) && page=$(curl -fsS $url/) && echo \"$page\" | grep -q '<title>verk live</title>' && js=$(echo \"$page\" | grep -o '/assets/[A-Za-z0-9._-]*\\.js' | head -1) && test -n \"$js\" && curl -fsS -D $h/hdr -o /dev/null $url$js && grep -qi '^content-type: text/javascript' $h/hdr && css=$(echo \"$page\" | grep -o '/assets/[A-Za-z0-9._-]*\\.css' | head -1) && curl -fsS -o /dev/null $url$css && test \"$(curl -s -o /dev/null -w '%{http_code}' $url/assets/..%2Fverk.py)\" = 404 && curl -fsS $url/api/runs | python3 -c 'import json,sys; assert \"runs\" in json.load(sys.stdin)'",
   "timeout_s": 60},
  {"id": "manual-look", "manual": "Run /verk:live and open the URL at a 1440 px wide window with at least one stalled or running run and one finished run. The dashboard shows grouped 44 px rows (Needs attention / Active / Finished) with labelled phase steppers; the run page shows the header, the stall callout if any, the phase stepper, the two-pane agent area, and Checks, Decisions and Activity cards; everything is dark, text uses Inter, nothing overflows horizontally, and the browser console shows no CSP errors. Note whether you would want to use it, and what to change."},
  {"id": "manual-agents", "manual": "During a real verk brainstorm (or review) in another repo, keep the run page open on that phase. The synthesizer shows as waiting with a started/done count while its reviewers run; each reviewer turns from running to done within 5 s of its finish being logged; clicking a finished reviewer shows its result file (from .verk/egm/reviewers/) or its last message."},
  {"id": "manual-no-node", "manual": "On a machine or container without Node, install the plugin from the branch and run /verk:live: the page loads with styles and scripts."}
]}
```

--------------------------------------------------------------------------------

*Drafted with EGM*
