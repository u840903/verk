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

## D11: The react-ts template now ships oxlint, not ESLint. Keep it?
*   **Phase / gate:** implement round 1, scaffolding `web/`
*   **Options:** keep oxlint and its `lint` script; delete it like the ESLint files the design names
*   **Chosen:** delete `.oxlintrc.json`, the `oxlint` devDependency and the `lint` and `preview` scripts
*   **Source:** judgment
*   **Why:** The design removes the template's linter and keeps only `dev`, `build` and `typecheck`; create-vite 9.4 swapped ESLint for oxlint, so the same rule applies. The template has no `src/vite-env.d.ts` (it uses `"types": ["vite/client"]` in `tsconfig.app.json` instead), so there was none to keep.

## D12: Which TypeScript version does the template pin?
*   **Phase / gate:** implement round 1, recording the version D9 asked for
*   **Options:** `~7.0.2` as pinned by `npm create vite@latest` (create-vite 9.4.0); a 6.x pin
*   **Chosen:** `~7.0.2`, unchanged from the template
*   **Source:** repo
*   **Why:** D9 says to use the template's pin and record it here; `tsc -b` with it type-checks the app and the Vite config without problems.

## D13: Which shadcn preset does `shadcn init -t vite` use non-interactively?
*   **Phase / gate:** implement round 1, `npx shadcn@latest init`
*   **Options:** `nova`, `vega`, `maia`, `lyra`, `mira`, `luma`, `sera`, `rhea` (the CLI asks for one unless `-p` is given)
*   **Chosen:** `-b base -p nova`, which writes style `base-nova`, base colour `neutral`, CSS variables and lucide icons
*   **Source:** judgment
*   **Why:** It is the CLI's first and plainest preset and gives exactly the Stack section's settings (Base UI, `neutral`, `cssVariables` true, blank `tailwind.config`).

## D14: Keep what the shadcn CLI generated as is?
*   **Phase / gate:** implement round 1, vendored components
*   **Options:** keep the `cn` and `shadcn` dependencies and the files as generated; rewrite them to clsx + tailwind-merge
*   **Chosen:** keep them; only drop an unused `import * as React` from `scroll-area.tsx`, swap the preset's Geist font for `@fontsource-variable/inter`, and replace the light and dark tokens in `index.css` with one dark-only palette
*   **Source:** judgment
*   **Why:** The CLI now emits `import { cn } from "cn"` and imports `shadcn/tailwind.css`, so later `shadcn add` runs keep working. The unused import fails `tsc -b` under the template's `noUnusedLocals`; Inter and dark-only are the design's choices.

## D15: How is a reviewer file tied to a reviewer, given the name pattern is ambiguous?
*   **Phase / gate:** implement round 1, `agent_list()` result files
*   **Options:** trust the pattern's reviewer group; check the name starts with `<phase>-<reviewer>-` and the rest is `<n>[-<m>].md`
*   **Chosen:** check the exact prefix for the entry's reviewer, after the name matches `REVIEWER_FILE_RE`
*   **Source:** judgment
*   **Why:** The greedy reviewer group reads `draft-egm-design-5-2.md` as reviewer `egm-design-5`, so a file with a `-2` suffix would never be found; the prefix check finds it and still lists the directory instead of building a path.

## D16: How are finish order and windows compared in the pairing pass?
*   **Phase / gate:** implement round 1, `agent_states()`
*   **Options:** by event timestamps; by position in the event log
*   **Chosen:** position in the log for windows, children and "finished after its last child"; timestamps only for result-file modification times
*   **Source:** judgment
*   **Why:** Timestamps have one-second resolution, so a synthesizer's finish and a reviewer's finish in the same second would tie; the log is append-only, so its order is exact.

## D17: When is a result from a file marked as an excerpt?
*   **Phase / gate:** implement round 1, `agent_list()` output
*   **Options:** never (the design only names answers ending in "…"); when the file was cut at 64 KB or 4000 characters
*   **Chosen:** when the file was cut
*   **Source:** judgment
*   **Why:** A cut file is as partial as a cut answer, and the page shows the same "excerpt" label for both.

## D18: Which agent does the run page show when the hash names none?
*   **Phase / gate:** implement round 1, run page agent area
*   **Options:** an empty "select an agent" pane; the newest running or waiting agent of the step, else the newest
*   **Chosen:** the newest running or waiting agent, else the newest; the hash still wins when it names an agent in the step
*   **Source:** judgment
*   **Why:** The right pane is never empty when there are agents, and it opens on what is happening now.

## D19: How do Activity rows link to agents, when events carry no key?
*   **Phase / gate:** implement round 1, ActivityCard
*   **Options:** add keys to events on the server; match in the client by start time, type and ordinal (finishes by finish time and type)
*   **Chosen:** match in the client
*   **Source:** judgment
*   **Why:** The design changes no event or ticker shape, and the key is built from the same start time, type and ordinal, so the match is exact for starts.

## D20: Add a component beyond the design's list for the collapsible cards?
*   **Phase / gate:** implement round 1, frontend components
*   **Options:** repeat the Card + Collapsible header in Checks, Decisions and Activity; add `SectionCard.tsx`
*   **Chosen:** add `web/src/components/SectionCard.tsx`
*   **Source:** judgment
*   **Why:** The three cards share the same fold header and styling; one small component keeps them identical.

## D21: Which colour does the "waiting" agent state use?
*   **Phase / gate:** implement round 1, status colours
*   **Options:** a new hue (violet); neutral with the hourglass icon and word
*   **Chosen:** neutral grey with an hourglass icon and the word "waiting"
*   **Source:** judgment
*   **Why:** The design limits colour to blue, amber, red and green; blue already means running, and the icon and word tell waiting apart.
