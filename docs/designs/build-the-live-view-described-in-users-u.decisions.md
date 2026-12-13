# Decisions made by verk

Choices made without the user while designing and building
[build-the-live-view-described-in-users-u.md](build-the-live-view-described-in-users-u.md). Review the `judgment` entries first.

## D1: Should the stall card's question and choices be stored in state or derived when read?
*   **Phase / gate:** egm-draft step 3, Author Decides Architecture (stall data)
*   **Options:** store `question` and `choices` in `state.stall`; derive them from a `STALL_CHOICES` constant, `stall.reason`, `stall.detail` and the latest `verify.json`
*   **Chosen:** derive them from a `STALL_CHOICES` constant in verk.py, with a test that keeps SKILL.md's step 10 table equal to it
*   **Source:** judgment
*   **Why:** It needs no state change and no change to how the skill asks. Every fact the question names (failing check ids, `first_error_line`, rounds run) is already on disk.

## D2: How is the machine-wide run index written safely by several runs at once?
*   **Phase / gate:** egm-draft step 3, Author Decides Architecture (run index format)
*   **Options:** JSON file rewritten under a lock; append-only JSONL without a lock; append-only JSONL with a lock for append and prune
*   **Chosen:** `~/.verk/runs.jsonl`, one line per registration, appended and pruned under `fcntl.flock` on `~/.verk/runs.lock`; readers take no lock and deduplicate
*   **Source:** judgment
*   **Why:** Appends alone would be safe without a lock, but pruning rewrites the file, and a lock is the simplest way to stop a prune from dropping a concurrent append. flock exists on macOS and Linux, the two places verk runs.

## D3: How is the event log capped without losing lines from concurrent writers?
*   **Phase / gate:** egm-draft step 3, Author Decides Architecture (event log retention)
*   **Options:** writer rotates by rename without a lock; writer rotates by rename under a lock; server prunes
*   **Chosen:** each writer takes `fcntl.flock` on `.verk/events.lock`, renames `events.jsonl` to `events.1.jsonl` when it passes 1 MB, then appends one line
*   **Source:** judgment
*   **Why:** Two hooks and verk.py can write at the same moment; without the lock two writers could both rotate and lose the newer file. The server never writes, as the brief's read-only rule requires.

## D4: Which hook events capture why each subagent was started and what it answered?
*   **Phase / gate:** egm-draft step 3, Author Decides Architecture (subagent activity)
*   **Options:** SubagentStart and SubagentStop; PreToolUse matched on the Agent tool plus SubagentStop; read the subagent transcript at SubagentStop
*   **Chosen:** PreToolUse with matcher `Agent|Task` (agent type, description, prompt excerpt) plus SubagentStop (agent type, `last_assistant_message` excerpt); the server pairs a finish with the oldest open start of the same agent type
*   **Source:** research: 1-hook-events.md
*   **Why:** SubagentStart carries only `agent_id` and `agent_type`, so it can't show the question; PreToolUse on the Agent tool is the only documented hook that sees the task text, and it fires only when an agent is spawned. `Task` is added to the matcher in case an older Claude Code names the tool that way.
*   **Evidence:** [Hooks reference, Claude Code Docs](https://code.claude.com/docs/en/hooks), fetched 2026-12-13; [Tools reference, Claude Code Docs](https://code.claude.com/docs/en/tools-reference), fetched 2026-12-13

## D5: Should the new hooks run async or synchronously?
*   **Phase / gate:** egm-draft step 3, hook configuration
*   **Options:** `"async": true`; synchronous with a short timeout
*   **Chosen:** synchronous, timeout 5 s, output redirected, exit 0 on any error
*   **Source:** research: 1-hook-events.md
*   **Why:** Claude Code kills async hooks still running at teardown in `-p` mode, which would lose the last SubagentStop lines; the hook only appends one line, so blocking costs little.
*   **Evidence:** [Hooks reference, Claude Code Docs](https://code.claude.com/docs/en/hooks), fetched 2026-12-13

## D6: When is the run's session id recorded?
*   **Phase / gate:** egm-draft step 3, Author Decides Architecture (event scoping)
*   **Options:** at the end of brainstorm, as today; right after `state init` in preflight
*   **Chosen:** right after `state init` in preflight (the brainstorm call stays, and is harmless)
*   **Source:** judgment
*   **Why:** Hooks log only for `state.session_id`; recording it early lets the dashboard show the scan and the brainstorm reviewers too. The Stop hook blocks only in unattended phases, so an earlier session id changes nothing about blocking.

## D7: When does a run count as "silent"?
*   **Phase / gate:** egm-draft step 3, status definitions
*   **Options:** fixed 15 minutes; 20 minutes, or 60 minutes while a subagent is open
*   **Chosen:** silent when an unattended phase has had no activity for 20 minutes, or 60 minutes while a started subagent has not finished; activity is the newest of `state.updated_at`, the newest event, round file and design-doc mtimes, and `.git/logs/HEAD` mtime
*   **Source:** judgment
*   **Why:** An implementer round is one subagent that can work for half an hour without any hook event, so a single short threshold would raise false alarms; the page always shows "last activity N min ago" next to the status.

## D8: Polling or server-sent events?
*   **Phase / gate:** egm-draft step 3, Author Decides Architecture (liveness transport)
*   **Options:** polling with ETag; server-sent events
*   **Chosen:** polling every 2 s with an ETag and 304 replies
*   **Source:** judgment
*   **Why:** The brief allows either ("Poll or server-sent events"); polling needs no long-lived connections on ThreadingHTTPServer and works the same through the container's published port.

## D9: Which default port does the server use?
*   **Phase / gate:** egm-draft step 5, server configuration
*   **Options:** a fixed port; a random port printed at start
*   **Chosen:** fixed default 7319, overridable with `--port` (0 picks a free port)
*   **Source:** judgment
*   **Why:** A fixed port keeps the URL stable for a bookmark and lets a second start find the running server; 7319 is not used by common dev tools.

## D10: How strict is the Host header check?
*   **Phase / gate:** egm-draft step 3, security
*   **Options:** exact `127.0.0.1:<port>`; hostname `127.0.0.1`, `localhost` or `[::1]` with any port
*   **Chosen:** hostname allowlist with any port
*   **Source:** judgment
*   **Why:** DNS rebinding is stopped by the hostname check alone; the port differs when the host reaches a container's server through a published port.

## D11: When may the server bind an address other than 127.0.0.1?
*   **Phase / gate:** egm-draft step 3, security
*   **Options:** any `--host`; `0.0.0.0` only inside verk's container
*   **Chosen:** `--host 0.0.0.0` is accepted only when `VERK_CONTAINER=1`; on the host it is an error
*   **Source:** brief: "Bind 127.0.0.1 only" and "In the container, it runs inside and is forwarded to your Mac's localhost"
*   **Why:** Docker can only forward to an address the server listens on inside the container, while the host must never listen beyond loopback.

## D12: How does the host dashboard find container runs?
*   **Phase / gate:** egm-draft step 3, Author Decides Architecture (container federation)
*   **Options:** bind-mount a host folder; one page per container; host discovers containers with the docker CLI and merges their API
*   **Chosen:** the host server runs `docker ps` (names starting `verk-`) and `docker port <name> 7319/tcp`, cached for 5 s, and merges each container's `/api/runs`, proxying its snapshots
*   **Source:** brief: "Container in v1 (owner decision, more work accepted) ... merges their runs into the one dashboard"
*   **Why:** The owner chose one merged dashboard; a bind mount was rejected because it gives the container write access to host files.

## D13: What happens to an earlier run's files when a new run starts in the same repo?
*   **Phase / gate:** egm-draft step 5, `state init`
*   **Options:** leave them; ignore files older than `started_at`; move them aside
*   **Chosen:** `state init` moves the earlier run's `.verk/` contents into `.verk/old/<timestamp>/` when a state file exists
*   **Source:** judgment
*   **Why:** It keeps the earlier run's evidence, and the new run's cards can never show the old run's rounds or reports.

## D14: Which state fields are added?
*   **Phase / gate:** egm-draft step 5, state schema
*   **Options:** none (events only); `run_id`, timestamps and `pr_url` in state v3
*   **Chosen:** state v3 with `run_id`, `started_at`, `updated_at`, `finished_at` and `pr_url`, backfilled for older files; a new `state set-pr <url>` action
*   **Source:** judgment
*   **Why:** A run id and timestamps are needed to tell reruns apart and to see a silent run; storing the PR URL means the server never has to call `gh`.

## D15: Does the ticker show the current tool call?
*   **Phase / gate:** egm-draft step 2, Goals
*   **Options:** yes, with PreToolUse/PostToolUse on every tool; no
*   **Chosen:** no
*   **Source:** brief: "Per-tool-call activity ... dropped from the original brief's 'current tool' on the owner's no-noise requirement"
*   **Why:** The owner asked for no noise; per-tool hooks would also start a process for every tool call in every session.

## D16: Where does the server code live?
*   **Phase / gate:** egm-draft step 3, component boundaries
*   **Options:** inside verk.py; a sibling module and a static HTML file
*   **Chosen:** `scripts/verk_live.py`, imported only by the `live` command, and `scripts/live/index.html`
*   **Source:** judgment
*   **Why:** verk.py stays a small CLI that hooks start quickly; the page is a real file that can be read and edited without Python string escaping.

## D17: How are free-text strings redacted?
*   **Phase / gate:** egm-draft step 3, security
*   **Options:** truncate only; one `redact()` over every free-text field, then truncate
*   **Chosen:** one `redact()` in verk.py that masks GitHub, Anthropic, Slack and AWS token shapes, `Bearer` values, `token=`/`secret=`/`password=`/`api_key=` values and runs of 32 or more base64 or hex characters, then truncates
*   **Source:** judgment
*   **Why:** Agent prompts, answers, `stall.detail` and `first_error_line` can contain command output; the brief says never log tool inputs whole.

## D18: How much of a subagent's question and answer is kept?
*   **Phase / gate:** egm-draft step 5, event schema
*   **Options:** the whole text; short excerpts
*   **Chosen:** the description (up to 120 characters), the first 600 characters of the prompt and the first 800 characters of the answer, redacted
*   **Source:** judgment
*   **Why:** It answers "why was it started and what did it say" while keeping each line under the 4 KB atomic-append limit and out of the "log inputs whole" rule.

## D19: How much history is shown and kept?
*   **Phase / gate:** egm-draft step 5, retention
*   **Options:** keep everything; numeric caps
*   **Chosen:** active runs first; runs finished in the last 72 hours under "Recently finished"; older runs behind a "Show older" toggle, at most 50 listed; the run index pruned to its newest 200 entries
*   **Source:** brief: "current and recently finished runs matter; old runs and event logs are capped"
*   **Why:** The owner cares about current and just-finished runs and wants some history; 72 hours covers a weekend.

## D20: What does `/verk live` do?
*   **Phase / gate:** egm-draft step 5, skill entry
*   **Options:** start a run with the prompt "live"; refuse; start the live view
*   **Chosen:** start the live view, the same as `/verk:live`
*   **Source:** judgment
*   **Why:** Nobody means a one-word feature called "live"; doing what the user meant is better than refusing.

## D21: How do the hooks find the run's state file?
*   **Phase / gate:** egm-draft step 3, hook fast path
*   **Options:** `git rev-parse` in a subprocess, as the Stop hook does today; walk up from `cwd` to the folder holding `.git`
*   **Chosen:** walk up from `cwd`, shared by the Stop hook and the new hook
*   **Source:** judgment
*   **Why:** The new hooks fire in every session with the plugin enabled; skipping a git subprocess makes the "not a verk run" exit cheap.

## D22: Is the plugin version bumped?
*   **Phase / gate:** egm-draft step 5, release
*   **Options:** keep 0.4.0; 0.5.0
*   **Chosen:** 0.5.0 in `.claude-plugin/plugin.json`
*   **Source:** judgment
*   **Why:** It adds a skill, hooks and state v3; `/api/health` reports this version so a running server from an older install is replaced.

## D23: Should the run index be one shared file or one file per run? (revisits D2)
*   **Phase / gate:** egm-resolve step 4, finding M14
*   **Options:** shared `runs.jsonl` with flock, append, prune and read-time dedupe (D2); one file per run, `~/.verk/runs/<run_id>.json`, written by atomic replace
*   **Chosen:** one file per run; re-registering overwrites it, pruning deletes the oldest files beyond 200, no lock and no dedupe
*   **Source:** judgment
*   **Why:** Each file is written atomically, so concurrent runs can't lose each other's entries; it removes the lock, the dedupe rule and the prune-versus-append race. D2's options were all one shared file.

## D24: Should agent starts and finishes be paired exactly with a third hook?
*   **Phase / gate:** egm-resolve step 4, finding M15 (PROPOSE FIX: PostToolUse pairing by `tool_use_id`)
*   **Options:** add PostToolUse on `Agent|Task` and pair by `tool_use_id`; keep oldest-open-start-of-the-same-type pairing and document its limit
*   **Chosen:** keep type pairing; the ticker shows each finish as its own line, and the expanded start shows the paired answer only as "probably"; declined the third hook
*   **Source:** judgment
*   **Why:** Background agents return a launch acknowledgement from PostToolUse, so SubagentStop is still needed for the answer; the count of open agents per type, which drives the status, is exact either way. A third hook adds cost outside the Goals.

## D25: Should Notification, SessionEnd and StopFailure hooks give faster, more specific alarms?
*   **Phase / gate:** egm-resolve step 4, finding M16
*   **Options:** add the three hooks and new statuses; keep `silent` and list them as a future improvement
*   **Chosen:** keep `silent`; listed under Future Improvements; declined
*   **Source:** judgment
*   **Why:** Notification fires in every session, against the low-cost goal, and the extra statuses add work the Goals don't ask for.

## D26: How much is a container's reply checked before the host serves it?
*   **Phase / gate:** egm-resolve step 4, finding M6
*   **Options:** pass through; full schema validation dropping unknown fields; parse and re-serialize with a size cap, own headers and the id regex
*   **Chosen:** parse as JSON under a 2 MB cap, check run ids against the id regex, re-serialize, and always reply with the host's own `application/json` headers; declined full schema validation
*   **Source:** judgment
*   **Why:** The page draws all text with `textContent` and only http(s) links, so re-serialized JSON with host headers can't run code; full validation is extra machinery.

## D27: Should the server cache snapshots to save work per poll?
*   **Phase / gate:** egm-resolve step 4, finding M7
*   **Options:** stat-fingerprint ETag, per-run parse cache, background container refresh; keep full rebuild per poll and fix the ETag
*   **Chosen:** remove `generated_at` from the body so the body hash ETag can match; no caches; declined the cache parts
*   **Source:** judgment
*   **Why:** There is no performance target, the files are small, and the brief caps history; caches add staleness bugs.

## D28: Is there a separate per-container page and a `container/run live` command?
*   **Phase / gate:** egm-resolve step 4, finding M28
*   **Options:** `container/run live` prints and starts the container's own page; no extra command, `attach` starts the server and the host dashboard merges it
*   **Chosen:** no extra command; `attach` starts the server before it opens tmux
*   **Source:** brief: "Container in v1 (owner decision, more work accepted) ... merges their runs into the one dashboard"
*   **Why:** The owner chose one merged dashboard; a second entry point adds surface without a goal.

## D29: When is a run "silent"? (revisits D7)
*   **Phase / gate:** egm-resolve step 4, findings M4, M5
*   **Options:** D7 as written; also treat an open verify like an open agent and apply an idle rule to attended phases
*   **Chosen:** unattended phases: silent after 20 minutes without activity, or 60 minutes while an agent or a verify run is open; attended phases: silent after 2 hours without activity
*   **Source:** judgment
*   **Why:** A long test or metric check writes nothing until it ends, and an abandoned brainstorm would otherwise read "with you" forever; one rule with two thresholds covers both.

## D30: Is `--host` a flag? (revisits D11)
*   **Phase / gate:** egm-resolve step 4, Stage 8 nit N3
*   **Options:** `--host` flag allowed only in the container; no flag, bind `0.0.0.0` exactly when `VERK_CONTAINER=1`
*   **Chosen:** no flag; the server binds `0.0.0.0` when `VERK_CONTAINER=1`, otherwise `127.0.0.1`
*   **Source:** brief: "Bind 127.0.0.1 only" and "In the container, it runs inside and is forwarded to your Mac's localhost"
*   **Why:** The only other legal value is tied to the container, so the flag and its error path add nothing.

## D31: Where does `STALL_CHOICES` live? (revisits D1's location)
*   **Phase / gate:** egm-resolve step 4, finding M11
*   **Options:** verk.py; verk_live.py; a `stall-choices` CLI that the skill calls
*   **Chosen:** verk_live.py, its only reader, with a test that parses SKILL.md step 10's table and compares
*   **Source:** judgment
*   **Why:** verk.py never uses the choices; a CLI call would change the skill's stall step for no gain.

## D32: What happens to nested agents if their hooks carry another session id?
*   **Phase / gate:** egm-resolve step 4, finding M2 (and Stage 5 I3, read-time filtering)
*   **Options:** log every event whose cwd is in the run's repo and filter when reading; keep the session gate and accept that nested agents may be missing
*   **Chosen:** keep the session gate; if the manual check shows nested agents carry another session id, they are not logged and CUJ 2 shows only the agents the main session spawned
*   **Source:** judgment
*   **Why:** Logging other sessions' prompts in the same repo widens what is written, against the brief's "never log tool inputs whole".

## D33: Should the snapshot keep the last good parse of a broken file?
*   **Phase / gate:** egm-resolve step 4, Stage 8 nit N5
*   **Options:** cache the last good parse by path and mtime; report an `errors` entry and leave that card's facts empty
*   **Chosen:** report an `errors` entry, no cache
*   **Source:** judgment
*   **Why:** state and verify files are now written atomically and torn event lines are skipped, so a cache would only hide real corruption.

## D34: Which characters count as "base64" in redact()?
*   **Phase / gate:** implement round 1, redaction regex for long secret-like runs
*   **Options:** standard alphabet `A-Za-z0-9+/` (with `=` padding); URL-safe alphabet with `-` and `_` added
*   **Chosen:** standard alphabet only, runs of 32 or more with at least one digit and one letter, 40-character lowercase hex exempt
*   **Source:** judgment
*   **Why:** Adding `-` and `_` would mask ordinary slugs, branch names and test ids in prompts and error lines; the named token patterns (`ghp_`, `sk-ant-`, `xox?-`, `AKIA`, `token=`) already cover the common URL-safe secrets.

## D35: What is the length limit of `first_error_line` in events and the stall card?
*   **Phase / gate:** implement round 1, event field limits
*   **Options:** no limit (only the 4096-byte line cap); 160 like the summary; 300
*   **Chosen:** 300 characters, `…` included
*   **Source:** judgment
*   **Why:** The design lists limits for the other free-text fields but not this one; 300 keeps a typical compiler or assertion line whole while leaving room for the rest of the event.

## D36: How do the stopped column and column 00 of an empty repo look?
*   **Phase / gate:** implement round 1, column rules
*   **Options:** stopped column `in_progress` with `stopped: true`; stopped column `failed`; column 00 always `na` in an empty repo; `na` except while it is the current column
*   **Chosen:** the stopped column keeps `look: in_progress` with `stopped: true` (the page draws it grey as "stopped here"), and column 00 is `na` in an empty repo except while the run is in preflight
*   **Source:** judgment
*   **Why:** "Missing data never shows as failed" rules out `failed` for a run the user stopped; a preflight that is running in an empty repo is still the current step, so hiding it as `na` would leave no column in progress.

## D37: What does the snapshot's `stall` hold for a `target` stall?
*   **Phase / gate:** implement round 1, stall card
*   **Options:** a card with no choices; null, with `evaluation: true` carrying the fact
*   **Chosen:** null
*   **Source:** judgment
*   **Why:** No question is asked for `target`, and CUJ 5 says such a run shows an "Evaluation PR" badge and no alarm; an empty stall card would be drawn in the alarm colour.

## D38: What extra fields does the snapshot carry for the ticker and header?
*   **Phase / gate:** implement round 1, snapshot shape
*   **Options:** only the fields the design lists; add `open_agents`, `open_verify` and, on each `agent_started` event, `open`, `answer`, `answer_uncertain` and `finished_ts`
*   **Chosen:** add them
*   **Source:** judgment
*   **Why:** The page must show "running N min" for open agents and "probably answered:" with the paired answer; computing the pairing once in Python keeps open_items() the single place for that rule.

## D39: What happens to an unreadable `state.json`, and to a container reply that is too big or not JSON?
*   **Phase / gate:** implement round 1, error handling in the reader
*   **Options:** broken state shown as `missing`; shown with an `errors` entry and the other facts empty. Bad container reply: dropped silently; container listed as `unreachable`
*   **Chosen:** a broken state file gives an `errors` entry and the run keeps its index entry (status from an empty state, never `missing`); a bad container reply lists that container as `unreachable`
*   **Source:** judgment
*   **Why:** `missing` means the file is gone, which would hide real corruption (D33); and a footer line for a container whose reply was dropped tells the owner why its runs aren't listed.

## D40: Does the server remove `~/.verk/live.json` when it stops?
*   **Phase / gate:** implement round 1, lifecycle
*   **Options:** delete it on exit; leave it
*   **Chosen:** leave it
*   **Source:** judgment
*   **Why:** `live stop` and the reuse check already confirm the pid through the health endpoint, so a stale file is harmless, and deleting it on exit could race with a new server that just wrote it.
