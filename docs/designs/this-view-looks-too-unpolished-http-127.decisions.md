# Decisions made by verk

Choices made without the user while designing and building
[this-view-looks-too-unpolished-http-127.md](this-view-looks-too-unpolished-http-127.md). Review the `judgment` entries first.

## D1: Where do the frontend source and its build output live?
*   **Phase / gate:** egm-draft step 3, Author Decides Architecture (repo layout)
*   **Options:** source in `web/`, Vite builds into `scripts/live/` and the output is committed; source and output both under `scripts/live/`; build output in a new top-level `dist/` with the server path changed
*   **Chosen:** source in `web/`, output in `scripts/live/` (committed)
*   **Source:** brief: "Source lives in `web/`. Vite builds into `scripts/live/` (`index.html` plus `assets/`, with `emptyOutDir`), and the output is committed."
*   **Why:** `PAGE = HERE / "live" / "index.html"` stays valid, the container copy and the plugin cache already ship `scripts/`, and source code is kept out of the shipped page folder.

## D2: How does the agent view pair starts with finishes, now that the capture spike and id-based pairing are skipped?
*   **Phase / gate:** egm-draft step 3, Author Decides Architecture (agent data model)
*   **Options:** keep today's oldest-first pairing by agent type and merge later finishes with the same `agent_id` into the first one; add PostToolUse/SubagentStart hooks for exact ids; pair by time windows only
*   **Chosen:** keep today's pairing by type, merge repeated finishes by `agent_id`, drop empty-type finishes
*   **Source:** brief: "No raw-payload capture spike and no reworked id-based pairing in this release ... merge repeated finishes from one `agent_id` into one entry"
*   **Why:** The owner chose to skip the spike. This keeps D24 of the earlier live view design in force and adds only the fixes the brief names.

## D3: How is a node's result found when the agent's last message is null?
*   **Phase / gate:** egm-draft step 3, Author Decides Architecture (result source)
*   **Options:** reviewer files the synthesizer writes to `.verk/egm/reviewers/<phase>-<reviewer>.md`, matched by reviewer name, phase and modification time; read the agent transcript; leave it null
*   **Chosen:** reviewer files under `.verk/egm/reviewers/`, which verk's SKILL.md asks the synthesizer to write
*   **Source:** brief: "show the agent's result from its EGM report file when `answer` is null (Q4)" and "Transcripts are excluded"
*   **Why:** EGM reviewers have only Read, Grep and Glob, so they cannot write their own files. The synthesizer can write, and verk already sets its task text in SKILL.md step 3.

## D4: Which frontend stack versions and which shadcn primitive library?
*   **Phase / gate:** egm-draft step 3, Author Decides Architecture (frontend stack)
*   **Options:** shadcn/ui on Base UI with Tailwind v4; shadcn/ui on Radix with Tailwind v4; Tailwind v3 with a config file
*   **Chosen:** shadcn/ui on Base UI (CLI default), Tailwind CSS 4.3 via `@tailwindcss/vite`, Vite 8.4, React 19.3, TypeScript 7.0 (6.x if a tool needs the old JS API), Node 22, fonts from `@fontsource-variable/inter`
*   **Source:** research: 1-shadcn-vite-stack.md
*   **Why:** Base UI is what `shadcn add` now installs by default, so later components need no flags, and it documents how to stop its injected style elements.
*   **Evidence:** [shadcn/ui changelog: Base UI as the default](https://ui.shadcn.com/docs/changelog/2026-07-base-ui-default), July 2026; [Base UI CSP Provider](https://base-ui.com/react/utils/csp-provider), v1.9.0; [Vite build options](https://vite.dev/config/build-options), v8.4.2; [npm dist-tags for react](https://registry.npmjs.org/-/package/react/dist-tags), 2026-12-13

## D5: Does the CSP drop `'unsafe-inline'` for styles too?
*   **Phase / gate:** egm-draft step 3, CSP
*   **Options:** `style-src 'self'` with Base UI's `CSPProvider disableStyleElements`; keep `style-src 'self' 'unsafe-inline'`
*   **Chosen:** keep `'unsafe-inline'` for styles, drop it for scripts; still wrap the app in `CSPProvider disableStyleElements`
*   **Source:** judgment
*   **Why:** The research marks style injection by some libraries as unverified, and no automated check opens a real browser, so a blocked style would only show up in the manual check. On a loopback, read-only page, inline styles add little risk; inline scripts were the real exposure.

## D6: Add a per-agent detail endpoint so the run snapshot carries only metadata?
*   **Phase / gate:** egm-resolve step 4, resolve instruction (catalyst C1)
*   **Options:** add `GET /api/runs/<id>/agents/<key>`; keep prompt and result in the run snapshot, capped
*   **Chosen:** keep them in the run snapshot; build agents only for the run payload, not the dashboard
*   **Source:** judgment
*   **Why:** The endpoint adds a route, container proxy passthrough and an older-server fallback that no Goal asks for. The run payload is loopback-only and answered with 304 when unchanged.

## D7: How are reviewer result files named and matched?
*   **Phase / gate:** egm-resolve step 4, resolve instruction (C2)
*   **Options:** fixed names per phase and reviewer, overwritten; never-overwritten names with a stage number and a numeric suffix, bound to an entry by a time window; copy sections out of the stage reports
*   **Chosen:** `<phase>-<reviewer>-<n>[-<m>].md` under `.verk/egm/reviewers/`, never overwritten, bound to the entry whose window (its start up to the next start of the same type) holds the file's modification time
*   **Source:** judgment
*   **Why:** Re-runs and repeated stages no longer collide, and the window keeps one entry from showing another's result. Stage report sections are written in free form and the brainstorm phase has none.

## D8: Should verk tell the synthesizer to run reviewers in the foreground instead of writing result files?
*   **Phase / gate:** egm-resolve step 4, resolve instruction (zoom-out Z2)
*   **Options:** foreground reviewers so answers are recorded; keep result files
*   **Chosen:** keep result files
*   **Source:** repo: `.verk/events.jsonl` in this repo, review-phase reviewers dispatched by verk's main thread
*   **Why:** Those reviewers were not run by a synthesizer and still finished with `answer: null`, so how agents are run is not something verk's instructions control here.

## D9: Which TypeScript version and font CSS entry?
*   **Phase / gate:** egm-resolve step 4, resolve instruction (nits)
*   **Options:** pin TypeScript 7.0; pin 6.x; use what the Vite react-ts template pins
*   **Chosen:** use the TypeScript version the `npm create vite@latest` react-ts template pins, and record it in this file; import the package's default CSS entry of `@fontsource-variable/inter`
*   **Source:** judgment
*   **Why:** The template's pin is tested with its own `tsc -b` setup, which removes the open question about TypeScript 7's native compiler.

## D10: Add `output_sha256` to the stamp, or a Report-Only CSP header?
*   **Phase / gate:** egm-resolve step 4, resolve instruction (catalyst nits)
*   **Options:** add them; leave them out
*   **Chosen:** leave them out
*   **Source:** judgment
*   **Why:** `web-build-fresh` already compares the output with a fresh build, and a Report-Only header gives no signal without a reporting endpoint, which the read-only server should not have.
