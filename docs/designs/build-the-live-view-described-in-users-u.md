# verk live view

*   **Author:** Jan K. Griffioen-Järfalk
*   **Status:** Proposed
*   **Date:** 2026-12-13

## Overview

verk is a Claude Code plugin that takes a feature prompt to a GitHub pull
request: it brainstorms with the user, then designs, reviews and implements on
its own (see [verk's design](verk.md)). This design adds `verk.py live`, a
read-only web page on this Mac, at `http://127.0.0.1:7319`, that shows every
verk run on the machine as it happens.

The dashboard lists current and recently finished runs. Clicking a run opens
its flow view, which has:

*   seven numbered phase columns, from 00 Preflight to 06 PR, with the
    unattended block (02 Draft to 06 PR) outlined;
*   a stall card in an alarm colour;
*   a decisions strip;
*   an evidence card with before and after numbers;
*   an activity ticker with no per-tool-call lines.

For each subagent, the ticker shows why it was started (its task description
and the start of its prompt) and what it answered.

The owner starts the server by hand with a new `/verk:live` skill. Runs inside
verk's Docker containers appear on the same dashboard.

The view only reads files. verk.py writes a few new things, and so do two new
hook entries plus the existing Stop hook:

*   a machine-wide run index (`~/.verk/runs/<run_id>.json`);
*   a per-run event log (`.verk/events.jsonl`);
*   five new state fields (state v3).

Choices made while designing this are numbered D1 to D33 in the
[decisions file](build-the-live-view-described-in-users-u.decisions.md);
later entries revisit some earlier ones (D23 revisits D2, D29 revisits D7,
D30 revisits D11, D31 revisits D1).

## Background

The terms below come from verk itself and are used throughout.

*   **Phases.** A run moves through `preflight`, `brainstorm` (both with the
    user present, "attended"), then `draft`, `review`, `freeze`, `implement`
    and `pr` (unattended), and ends in `done` or `stopped`. The phase is in
    `.verk/state.json`, which `scripts/verk.py` writes atomically.
*   **EGM.** The Elephant-Goldfish Model, a separate Claude Code plugin that
    verk uses to brainstorm, draft and review the design. Its review runs
    reviewer subagents, sometimes through a "synthesizer" subagent that
    spawns them, and writes `*_report.md` files into `.verk/egm/`. The last
    one is `consolidated_review_report.md`.
*   **Checks and rounds.** The design doc ends with a Verification Plan: a
    JSON list of checks (shell commands). `verk.py verify` runs them and
    writes a report, `verify.json`, with one result per check (`passed`,
    `first_error_line`, and the last 40 lines of output in `stdout_tail` and
    `stderr_tail`). In an existing repo (`kind: existing`, as opposed to
    `empty`, a repo with no code), verk first runs the repo's own build and
    tests as a "probe" (`.verk/probe/verify.json`), then runs the plan on the
    untouched code as round 0, the baseline (`.verk/rounds/0/verify.json`).
    Implement rounds 1 to n each write `.verk/rounds/<n>/verify.json`. A
    baseline check that already failed on round 0 is `known_failing` and
    doesn't block. A metric check measures a number against a target.
    `mode` is `harness` while a measurement tool is built first, then
    `build`.
*   **Stalls.** When a run can't continue it records `state.stall` =
    `{reason, detail}` and asks the user one question in the Claude session.
    `verk.py stall` raises `repeat` (the same failures three rounds running),
    `cap` (the round cap, `round_cap`, is reached) or `target` (only metric
    targets missed; the run then opens a draft "evaluation" PR instead of
    asking). The skill raises `refused` (auto mode refused a command),
    `uncommitted`, `egm:<phase>` and `script:<command>` through
    `verk.py state set-stall`. The choices per reason are in step 10 of
    `skills/verk/SKILL.md`: "Hint and continue", "More rounds" (raise the
    cap), "Retry phase" and "Stop". `repeat_count` counts repeated rounds.
*   **The Stop hook.** verk's existing hook runs when the session's turn
    ends. In an unattended phase with no stall, it returns
    `decision: block`, which sends Claude back to work, because ending a turn
    there means waiting for a human nobody is watching.
*   **The decisions file.** Every choice verk makes without the user is an
    entry `## D<n>: <question>` with `Phase / gate`, `Options`, `Chosen`,
    `Source`, `Why` and, for `research`, `Evidence` links. Sources rank, in
    the PR body's order: `judgment (unlisted gate)`, `judgment`, `research`,
    `repo`, `convention`, `brief`.

## The Problem

A verk run works unattended for an hour or more, from draft to PR. The only
way to see what it is doing is to read `.verk/state.json`, list `.verk/rounds/`
and scroll the Claude session. The owner wants a visual view that shows at a
glance:

*   where each run is;
*   what it is doing right now, and why;
*   what it decided without them;
*   which question it is stuck on, if any.

Today none of this is visible from outside the session, and some of it is not
written down at all:

*   the stall's choices exist only in SKILL.md;
*   the PR URL is never saved;
*   state has no timestamps, so a crashed session looks "running" forever;
*   nothing records which subagent is working or what it was asked.

The solution is three parts:

*   a few new writes at points where verk already runs;
*   a stdlib HTTP server that turns a run's files into one JSON snapshot;
*   one static HTML page that draws the snapshot as columns of cards.

## Goals

*   **See every run in one place.** Every run started on this machine (and in
    any running verk container) appears on one dashboard. Active runs come
    first, then runs finished in the last 72 hours. Older runs sit behind a
    "Show older" toggle.
*   **See where a run is.** The flow view has seven columns:
    *   00 Preflight
    *   01 Brainstorm
    *   02 Draft
    *   03 Review
    *   04 Freeze + baseline
    *   05 Implement
    *   06 PR

    Each card has one of five looks: not applicable, not reached, in
    progress, done or failed. The unattended block, columns 02 to 06, is
    outlined.
*   **See a run's status as one label.** The status is one of `running`,
    `with_you` (an attended phase), `stalled`, `silent`, `done`, `stopped`
    or `missing`, shown next to "last activity N min ago". A run that ended
    on a missed metric target also carries an "Evaluation PR" badge.
*   **See the stall question.** When a run is stalled, a side card shows the
    question verk asked and its choices. They are shown, not answerable.
*   **See what is being done and why.** The ticker shows, newest first:
    *   phase changes;
    *   each verify check starting and finishing;
    *   stalls raised and answered;
    *   the PR opening;
    *   each subagent's start, with its type, task description and the first
        600 characters of its prompt;
    *   each subagent's finish, with the first 800 characters of its answer.

    Agent entries expand on click.
*   **See the decisions.** The decisions strip lists the decisions file's
    entries in the PR body's source order. `research` entries show their
    Evidence links.
*   **See the evidence.** The evidence card compares the baseline (round 0)
    with the latest round: each check's pass or fail, the test count, and
    each metric's median per round as a sparkline.
*   **Start it with one command.** `/verk:live` starts the server in the
    background, prints the URL and reuses a running server of the same
    version. `/verk:live stop` stops it.
*   **Cost little in other sessions.** No hook runs on ordinary tool calls.
    The new hooks start a short Python process only when an agent is
    spawned, when a subagent finishes, or at the end of a turn (the existing
    Stop hook), and exit before any subprocess when the session is not a
    verk run.

## Non-Goals

*   **Answering stalls or any other input from the page.** The page is
    read-only. Stall questions are still answered in the Claude session.
*   **A hosted page or phone access.** The host server binds 127.0.0.1 only.
*   **Showing each tool call** (file reads, commands, edits). The owner
    dropped the brief's "current tool" item to keep the ticker free of noise
    (D15).
*   **Calling `gh` from the server.** verk stores the PR URL itself. The
    server's only subprocess is `docker`, for finding containers.
*   **Parsing EGM's report contents.** The Review card shows which reports
    exist and when they changed, not what they say.
*   **A measured performance target.** There is none. Hook cost is bounded by
    narrow matchers and an early exit, not by a metric.
*   **A viewer for containers created before this version.** They have no
    published port. The dashboard lists them as "no live port: recreate the
    container to get one", and never recreates them itself.

## Open Questions

*   **Session id inside subagent hooks.** The examples in the Claude Code
    hooks reference show subagent hook events carrying the parent session's
    `session_id`, but the reference doesn't state it as a rule. The manual
    check `manual-hook-payloads` (in the Verification Plan below) will
    settle it. If agents spawned by other subagents (such as reviewers
    spawned by EGM's synthesizer) carry another id, they are not logged, and
    the ticker shows only the agents the main session spawned (D32).

## Critical User Journeys (CUJs)

### CUJ 1: Glance at all runs

*   **Given**: two verk runs are active in two repos, and one finished
    yesterday.
*   **When**: the owner types `/verk:live` in any Claude session and opens the
    printed URL.
*   **Then**: the dashboard lists the two active runs first. Each shows its
    repo name, slug, status, current column and last activity. Below them,
    under "Recently finished", is yesterday's run with its PR link.

### CUJ 2: Follow an active run

*   **Given**: a run is in phase `review`, and EGM's synthesizer is running
    reviewers.
*   **When**: the owner clicks the run.
*   **Then**: the flow view shows the Review column in progress and the
    unattended block outlined. The ticker shows "egm-synthesizer started:
    <description>". Clicking that entry shows the first 600 characters of its
    prompt. The page updates every 2 seconds without a reload. If the Open
    Question resolves as hoped, each reviewer's start and finish also appear,
    with the first 800 characters of its answer.

### CUJ 3: Spot a stall

*   **Given**: a run stalled with reason `repeat` after its fourth round.
*   **When**: the owner looks at the dashboard.
*   **Then**: the run's status reads `stalled` in the alarm colour. Its flow
    view shows a stall card with:
    *   the failing check ids;
    *   their `first_error_line` (redacted);
    *   "4 rounds run";
    *   the three choices: "Hint and continue", "More rounds", "Stop".

    The card says the question is answered in the Claude session.

### CUJ 4: Notice a silent run

*   **Given**: a run in phase `implement` has written nothing for 25 minutes,
    and no subagent or verify run is open.
*   **When**: the owner looks at the dashboard.
*   **Then**: the status reads `silent`, with "last activity 25 min ago". This
    covers a crashed session, a usage limit or a permission prompt.

### CUJ 5: Review a finished run

*   **Given**: a run ended with phase `done` and stored a PR URL.
*   **When**: the owner opens it.
*   **Then**: all columns show done, and column 06 links to the PR. The
    evidence card shows each check's baseline and final results, and the
    decisions strip lists its decisions. If the run ended on `stall:target`,
    its status is `done` with an "Evaluation PR" badge, not an alarm.

### CUJ 6: See a container run on the same dashboard

*   **Given**: the owner started a run with `container/run start owner/repo`
    on this version.
*   **When**: they open the host dashboard.
*   **Then**: the container's run appears in the list, marked with the
    container name. Its flow view works the same as a local run's.

## Technical Plan (Architecture)

### Components

```text
 writers (existing code paths)                    reader (new, read-only)
 -------------------------------------            -----------------------------
 verk.py state init/set/set-session/set-stall/ ┐
         answer-stall/set-freeze/set-pr        ├─▶ .verk/state.json (v3)
 verk.py verify / baseline / stall ────────────┤   .verk/rounds/<n>/verify.json
                                               └─▶ .verk/events.jsonl ──┐
 hooks: PreToolUse(Agent|Task), SubagentStop, ───▶ .verk/events.jsonl   │
        Stop   (verk.py hook / stop-hook)                               ├─▶ verk_live.snapshot()
 verk.py state init / set-session ──────────────▶ ~/.verk/runs/*.json ──┘     (files -> dict)
                                                                                    │
                                          docker ps / docker port ──▶ verk_live server
                                          (host only, every 5 s)      127.0.0.1:7319
                                                                       GET /, /api/*
                                                                            │ poll 2 s, ETag
                                                                            ▼
                                                                 scripts/live/index.html
```

### Who writes and who reads each file

This table is the complete list of files the server reads; it reads nothing
else.

| File | Writer | How written | Server reads |
| :--- | :--- | :--- | :--- |
| `.verk/state.json` | verk.py | atomic replace (existing) | contents |
| `.verk/rounds/<n>/verify.json`, `.verk/probe/verify.json` | verk.py `verify`, `baseline` | changed to atomic replace | contents, minus output tails |
| `.verk/events.jsonl`, `.verk/events.1.jsonl` | verk.py commands, `verk.py hook`, Stop hook | one write per line under a lock on `.verk/events.lock`; rotated by rename at 1 MB | contents |
| `.verk/events.lock` | event writers | created empty | never |
| `~/.verk/runs/<run_id>.json` | verk.py `state init`, `set-session` | atomic replace; prune deletes the oldest beyond 200 | contents |
| `~/.verk/live.json` | the server, at start | atomic replace | by `verk.py live` only |
| `~/.verk/live.log` | the detached server | its stdout and stderr | never |
| `.verk/old/<stamp>/` | `state init` (archive) | `os.rename` | never |
| `.verk/codebase.md`, `.verk/egm/concepts_brief.md` | verk skill, EGM (existing) | existing | exists, mtime, first H1 |
| `.verk/egm/*_report.md` | EGM (existing) | existing | names, mtimes |
| design doc, decisions file | verk skill (existing) | existing | H1 and mtime; decisions entries |
| `.git/logs/HEAD` | git | existing | mtime only |

The server and the page never write to a run's files or the run index. Only
writers prune or rotate. `~/.verk/` honours `VERK_HOME`, so tests never touch
the real one.

### State v3

`STATE_VERSION` becomes 3. New keys, backfilled as `None` for v1 and v2 files
in `load_state` (a fresh uuid is never invented on load):

*   `run_id`: 12 hex characters from `uuid4`, set at init.
*   `started_at`: ISO 8601 UTC, set at init.
*   `updated_at`: set by `save_state` on every write.
*   `finished_at`: set when the phase becomes `done` or `stopped`, through
    `state set` or `answer-stall stop`.
*   `pr_url`: set by the new `state set-pr <url>`.

`save_state` also writes `version: 3`, so a backfilled file is upgraded on its
next save. verk 0.4.0 can still read a v3 file: its `load_state` never checks
`version` (verk.py L100-106) and ignores keys it doesn't know.

`state init` also does two more things:

*   It records the session from `CLAUDE_CODE_SESSION_ID` if that is set. The
    skill calls `set-session` right after init as well, so the run has a
    session id even where that variable is missing (D6).
*   If `.verk/state.json` already exists, it first moves every entry of
    `.verk/` except `old/` into `.verk/old/<UTC stamp>/`, with the stamp
    `%Y%m%dT%H%M%SZ` and a `-2`, `-3` suffix if that folder exists (D13).

### Run index

Each run has one file, `~/.verk/runs/<run_id>.json` (D23):

```json
{"v": 1, "repo": "/abs/realpath", "slug": "...", "run_id": "...", "started_at": "...", "registered_at": "..."}
```

*   **When:** written on `state init` and on `set-session`, by atomic
    replace, so registering again overwrites the same file. Registering on
    `set-session` makes runs started before this version appear once they
    resume; such a run has no `run_id`, so it gets one at that moment, saved
    to its state.
*   **Pruning:** `state init` deletes the oldest files beyond 200, by
    `registered_at`.
*   **Reading:** an entry is shown as `missing` when its repo's `state.json`
    no longer exists, for 72 hours after `registered_at`, then hidden. It is
    hidden when the state file has a different `run_id` (the repo started a
    new run; the old run's files are in `.verk/old/`).
*   **Failures:** a failed index write prints a warning to stderr and never
    fails the command.

### Event log

One line per event in `.verk/events.jsonl`, encoded as UTF-8 with
`ensure_ascii=False`, at most 4096 bytes:

```json
{"v": 1, "ts": "2026-12-13T10:00:00Z", "session": "<id or null>", "source": "verk|hook",
 "kind": "<kind>", "summary": "<= 160 chars, redacted>", "...": "kind-specific fields"}
```

| Kind | Written by | Extra fields | Summary |
| :--- | :--- | :--- | :--- |
| `run_started` | `state init` | `slug`, `run_id` | `run started: <slug>` |
| `phase` | `state set`, `answer-stall stop`, `state init` | `phase` | `phase: <phase>` |
| `session` | `set-session` | none | `session recorded` |
| `stall_raised` | `set-stall`, `stall` | `reason`, `detail` (≤ 600) | `stalled: <reason>` |
| `stall_answered` | `answer-stall` | `choice` | `stall answered: <choice>` |
| `verify_started` | `verify`, `baseline` | `round` (`probe`, 0 or n) | `verify round <round> started` |
| `check_started` | `verify`, `baseline` | `round`, `check` | `check <check> started` |
| `check_finished` | `verify`, `baseline` | `round`, `check`, `passed`, `first_error_line` | `check <check> passed` or `check <check> failed: <first_error_line>` |
| `verify_finished` | `verify`, `baseline` | `round`, `passed` | `verify round <round> passed` or `failed` |
| `freeze` | `set-freeze` | `commit` | `design frozen at <short commit>` |
| `pr_opened` | `set-pr` | `url` | `PR opened` |
| `agent_started` | hook, PreToolUse | `agent_type`, `parent_type`, `description` (≤ 120), `prompt` (≤ 600) | `<agent_type> started: <description>` |
| `agent_finished` | hook, SubagentStop | `agent_type`, `agent_id`, `answer` (≤ 800 or null) | `<agent_type> finished` |
| `turn_end` | Stop hook | `blocked` | not shown in the ticker |

Rules:

*   **Where and with which session.** `append_event(repo_dir, kind, summary,
    **fields)` writes only when `<repo_dir>/.verk/state.json` exists, and
    reads the session from it (null if unreadable). So `verify --plan`, the
    probe, which runs right after `state init`, logs; a repo with no run
    gets no `.verk/`. Hook events are written only when the event's
    `session_id` equals `state.session_id`.
*   **Never fails a command.** Any error inside `append_event` is swallowed.
    It takes the lock with non-blocking attempts for at most 1 second, then
    gives up without writing.
*   **Redaction.** Every free-text field (`summary`, `detail`,
    `first_error_line`, `description`, `prompt`, `answer`) goes through one
    `redact()`. It replaces these with `[redacted]`:
    *   GitHub tokens (`ghp_`, `gho_`, `ghu_`, `ghs_`, `ghr_` followed by 20
        or more characters, `github_pat_…`);
    *   Anthropic keys (`sk-ant-…`), Slack tokens (`xox[abpr]-…`), AWS key
        ids (`AKIA` + 16);
    *   the value after `Bearer ` and after `token=`, `secret=`,
        `password=`, `api_key=` (also with `:`);
    *   runs of 32 or more base64 characters that contain at least one digit
        and one letter, except 40-character lowercase hex strings (git
        SHAs).

    It then truncates to the field's limit, with `…` counted inside the
    limit. Structured fields (`commit`, `url`, `run_id`, `check`, ids) are not
    redacted.
*   **Size.** If the encoded line is over 4096 bytes, `answer`, then
    `prompt`, then `detail` are halved in turn until it fits.
*   **Torn lines.** Readers skip a line that doesn't parse.
*   **Rotation.** At 1 MB the writer renames `events.jsonl` to
    `events.1.jsonl` (replacing any older one) before appending (D3).
*   **What the log drives.** The ticker, open agents and verify runs, and
    `last_activity`. The columns, status words, stall card and evidence come
    from `state.json` and the round files, so a lost event never moves a run
    to the wrong column.

### Hooks

`hooks/hooks.json` gets two new entries, both running
`python3 "${CLAUDE_PLUGIN_ROOT}"/scripts/verk.py hook` with a 5-second
timeout, synchronously (D5):

*   `PreToolUse` with matcher `Agent|Task`. The hook also checks that
    `tool_name` is exactly `Agent` or `Task`, so tools such as `TaskCreate`
    are ignored even if the matcher catches them. It reads
    `tool_input.subagent_type`, `tool_input.description` and
    `tool_input.prompt`, plus the top-level `agent_type` (present when the
    spawn happens inside a subagent) as `parent_type`.
*   `SubagentStop`, with no matcher. It reads `agent_type`, `agent_id` and
    `last_assistant_message`.

Any of these fields may be missing; the event is still written, with that
field null. A finish with no `last_assistant_message` shows as "finished, no
answer captured".

The existing Stop hook keeps its blocking decision and also appends a
`turn_end` event when the session matches. This is a deliberate change to
working code; `StopHookTest` keeps covering the blocking behaviour:

*   A new `resolve_run(event) -> (run_dir, state) | None` walks up from the
    event's `cwd` to the first folder holding `.git` (a folder or, in a
    worktree, a file) and loads `.verk/state.json` there (D21). It returns
    None if there is none or if the session doesn't match.
*   `stop_decision(state)` keeps today's rules and returns the block reason
    or None.
*   `cmd_stop_hook` calls both, prints the block decision as today, then
    appends `turn_end` (with `blocked`) in a separate `try`, so an append
    failure can't change the decision.

`verk.py hook` reads the event from stdin, dispatches on `hook_event_name`,
calls `resolve_run`, prints nothing and exits 0 on every path, so the tool
call is never blocked or changed. It never imports `verk_live`.

### Snapshot and status

`verk_live.snapshot(repo: Path, now: float) -> dict` is a pure function and
the only parser of a run's files. Output, version `api: 1`:

*   **Run fields:** `id`, `repo`, `repo_name`, `slug`, `run_id`, `phase`,
    `status`, `kind`, `mode`, `round`, `round_cap`, `repeat_count`,
    `started_at`, `updated_at`, `finished_at`, `last_activity`, `pr_url`,
    `evaluation` (true when `stall.reason == "target"`), `errors` (a list of
    `{file, message}` for files that failed to parse; that card's facts are
    left empty, D33).
*   **`columns`:** seven objects
    `{id, title, look, unattended, stopped, badge, items}`:
    *   `id` is `00` to `06`; `title` is the column title from Goals;
    *   `look` is `na`, `not_reached`, `in_progress`, `done` or `failed`;
    *   `unattended` is true for 02 to 06;
    *   `stopped` is true on the column where a stopped run ended;
    *   `badge` is `"evaluation"` on 06 for an evaluation run, else null;
    *   `items` is a list of `{label, value, na, href, mtime}`: `value` is a
        short string, `na` marks a fact that doesn't apply (the baseline in an
        empty repo), `href` is an http(s) link or null, `mtime` is ISO or
        null.
*   **`stall`:** null, or `{reason, detail, question, choices, rounds_run,
    failing}`:
    *   `rounds_run` is `round - 1`, because `verk.py stall` increments
        `round` after recording a stall (verk.py L821);
    *   `failing` is a list of `{id, first_error_line}` from
        `.verk/rounds/<round - 1>/verify.json`, for checks with
        `passed == false` and `counted != false`; for reasons other than
        `repeat` and `cap` it is empty;
    *   `question` is built as in SKILL.md step 10: for `repeat` and `cap`,
        "Stalled after <rounds_run> rounds. Failing: <id>: <line>; …"; for
        other reasons, "Stalled (<reason>): <detail>";
    *   `choices` is `stall_choices(reason)`.
*   **`decisions`:** `[{n, question, chosen, source, why, evidence: [{title,
    url}]}]`, sorted by source rank, then by n. An entry without a `## D<n>:`
    heading followed by the expected bullets becomes `{n, raw}`.
*   **`evidence`:** `{checks: [{id, kind, base, latest}], test_count: {base,
    latest}, metrics: [{id, target, by_round: [{round, median}]}]}`. `base`
    and `latest` are `pass`, `fail`, `known_failing` or null.
*   **`events`:** the newest 100 events, newest first, without `turn_end`.

`STALL_CHOICES`, a new constant in `verk_live.py` (D31):

| Reason | Choices |
| :--- | :--- |
| `repeat`, `cap` | Hint and continue, More rounds, Stop |
| `refused`, `uncommitted` | Hint and continue, Stop |
| `egm:*`, `script:*` | Retry phase, Stop |
| `target` | none (no question is asked) |
| anything else | Stop |

**Open items.** An `agent_started` is open until a later `agent_finished` of
the same `agent_type` closes it, oldest first. Counts per type are exact; when
two agents of the same type run at once, which answer belongs to which start
is a guess, so the expanded start says "probably answered:" (D24). A
`verify_started` is open until a `verify_finished` of the same round.

**Status rules**, the first that matches wins:

| Status | Rule |
| :--- | :--- |
| `missing` | the repo or its state file is gone |
| `stopped` | `phase == "stopped"` |
| `done` | `phase == "done"` |
| `stalled` | `stall` set and `stall.reason != "target"` |
| `silent` | unattended phase and no activity for 20 min, or 60 min while an agent or verify run is open; or attended phase and no activity for 2 h (D29) |
| `with_you` | `phase` in `preflight`, `brainstorm` |
| `running` | otherwise |

`last_activity` is the newest of `state.updated_at`, the newest event's `ts`
(including `turn_end`), the mtimes of `rounds/*/verify.json`, the design doc
and the decisions file, and the mtime of `.git/logs/HEAD`.

**Column rules:**

| Column | Phase | Facts shown | `na` when |
| :--- | :--- | :--- | :--- |
| 00 Preflight | preflight | codebase summary present; probe checks passed/failed | kind is `empty` |
| 01 Brainstorm | brainstorm | brief title (first H1 of `.verk/egm/concepts_brief.md`), mtime | never |
| 02 Draft | draft | design doc H1, mtime; number of decisions | never |
| 03 Review | review | each `.verk/egm/*_report.md` name and mtime; consolidated report present | never |
| 04 Freeze + baseline | freeze | freeze commit (short); round 0 passed/failed counts (an item with `na` in an empty repo) | never |
| 05 Implement | implement | per round: passed/failed counts; `round` of `round_cap`; `repeat_count`; `mode` | never |
| 06 PR | pr | PR link; `badge` | never |

Columns before the current phase's column are `done`, the current column is
`in_progress` (or `failed` when the run is stalled), and later ones are
`not_reached`. For `done`, every column is `done`. For `stopped`, the current
column is the last one with data, and gets `stopped: true`:

| Data found | Column |
| :--- | :--- |
| `rounds/1+` | 05 |
| `freeze_commit` | 04 |
| consolidated report | 03 |
| design doc | 02 |
| brief | 01 |
| otherwise | 00 |

Missing data never shows as `failed`.

### Server

`verk_live.py` builds a `http.server.ThreadingHTTPServer` with
`make_server(host, port, home) -> server`, where the handler reads the run
index from `home`. It accepts only GET:

*   `GET /`: `scripts/live/index.html`.
*   `GET /api/health`: `{"app": "verk-live", "version": <plugin.json
    version>, "api": 1, "pid": <pid>}`.
*   `GET /api/runs`: `{"api": 1, "runs": [<run summary>], "containers":
    [{"name", "state"}]}`. A run summary is the snapshot without `columns`,
    `decisions`, `evidence` and `events`, plus `current_column` and `where`
    (`"local"` or the container name). There is no timestamp in the body, so
    an unchanged dashboard gets 304s; the page shows its own "updated N s
    ago".
*   `GET /api/runs/<id>`: the full snapshot. A local id is the run's
    `run_id`. A container run's id is `c-<container name>~<run_id>`, and an
    id naming a container that discovery didn't find is a 404, as is any
    other id.

Request rules:

*   **Host header.** Its hostname must be `127.0.0.1`, `localhost` or
    `[::1]`, with any port (D10). Otherwise the reply is 403. This blocks DNS
    rebinding.
*   **Other methods** get 405.
*   **Headers.** No CORS headers. Every reply has `Cache-Control: no-store`
    and a Content-Security-Policy that allows only same-origin resources and
    inline script and style.
*   **ETag.** JSON replies carry an ETag, a hash of the body; a matching
    `If-None-Match` gets 304.
*   **Cost per poll.** `/api/runs` reads each indexed run's `state.json`,
    its events file and a few `stat` calls (at most 200 runs, usually a
    handful); `/api/runs/<id>` reads one run's files. No caching (D27).

**Containers (host only, D12).**

*   **When it looks.** Only when `docker` is on `PATH` and `VERK_CONTAINER`
    is not `1`.
*   **Finding containers.** At most every 5 seconds the server runs
    `docker ps --filter name=^verk- --format {{.Names}}`, then
    `docker port <name> 7319/tcp`, each with a 3-second timeout.
    `reset_discovery()` clears the 5-second cache (for tests).
*   **Merging.** It fetches `http://127.0.0.1:<host port>/api/runs` with a
    2-second timeout, and proxies `/api/runs/c-<name>~<id>` the same way.
*   **Treating replies as untrusted (D26).** A container reply is read up to
    2 MB, parsed as JSON, and dropped if it isn't an object or is too big.
    Run ids that don't match `^[a-f0-9]{12}$` are dropped. The host
    re-serializes the result and replies with its own headers and
    `Content-Type: application/json`, never the container's.
*   **Container state.** Each container is listed as `ok`, `no_port`
    (created before this version) or `unreachable`.

### Lifecycle (`verk.py live`)

*   **`verk.py live [--port N]`** (default 7319):
    1.  Unless N is 0, it probes `http://127.0.0.1:N/api/health` with a
        1-second timeout.
    2.  If the app is `verk-live` and the version matches, it prints
        `{"url": "http://127.0.0.1:N", "pid": ..., "reused": true}`.
    3.  If it is `verk-live` with another version and `~/.verk/live.json`
        names the same pid, it sends SIGTERM, waits up to 3 seconds for the
        port to free, and goes on to start. If the pids differ or
        `live.json` is missing, it exits 1 with "an older verk live server
        (pid P) holds port N; stop it or pass --port".
    4.  If something else answers on the port, it exits 1 with "port N is in
        use by another program; pass --port".
    5.  To start, it runs `verk.py live --foreground --port N` with
        `start_new_session=True`, stdin from `/dev/null` and output to
        `~/.verk/live.log`. It waits up to 5 seconds for a `live.json` whose
        `pid` equals the child's pid, then prints
        `{"url": "http://127.0.0.1:<port from live.json>", "pid": ...,
        "reused": false}`.
*   **`verk.py live --foreground [--port N]`.** It binds (to `0.0.0.0` when
    `VERK_CONTAINER=1`, else `127.0.0.1`, D30), writes `~/.verk/live.json`
    as `{port, pid, version, host}`, then prints one line and flushes:
    `{"url": "http://127.0.0.1:<port>", "port": ..., "pid": ..., "version":
    ..., "host": ..., "reused": false}`. The `url` always names `127.0.0.1`.
    It serves until SIGTERM or SIGINT; the SIGTERM handler raises
    `KeyboardInterrupt` in the main thread, which ends `serve_forever()`.
    `--port 0` picks a free port.
*   **`verk.py live stop`.** It reads `~/.verk/live.json`. If the health
    check on that port reports the same pid, it sends SIGTERM and prints
    `stopped`. Otherwise it prints `not-running`.

The `live` command prints with `json.dumps` on one line, not with verk.py's
`emit()`, which indents.

### Page (`scripts/live/index.html`)

> **Superseded.** The page is now a React app built from `web/`; see
> [this-view-looks-too-unpolished-http-127.md](this-view-looks-too-unpolished-http-127.md).
> This section describes the original hand-written page.

One HTML file with inline CSS and JS. It has no external assets, no build
step and no framework.

*   **Look.** A dark theme with one accent colour for running and the
    unattended outline, amber for `silent` and the evaluation badge, red for
    `stalled` and `failed`, and grey for not reached and not applicable.
*   **Routes.** `#/` is the dashboard and `#/run/<id>` is the flow view.
*   **Polling.** The page polls `/api/runs`, or `/api/runs/<id>` in the flow
    view, every 2 seconds with `If-None-Match`.
*   **Header.** It shows "updated N s ago". When the server stops answering, a
    banner reads "server not responding" so a dead server isn't mistaken for
    a quiet run.
*   **Dashboard.** Rows of run cards: repo name, slug, a status pill, a mini
    7-step bar showing the current column, last activity and the PR link. The
    sections are Active, Recently finished (72 h) and a "Show older" toggle
    (at most 50). Containers that are `no_port` or `unreachable` get a footer
    line.
*   **Flow view.** A CSS grid of 7 numbered columns, with columns 02 to 06
    inside one outlined region labelled "unattended". Clicking a card expands
    its items. To the right are the stall card (when present) and the
    evidence card. Below are the decisions strip and the ticker.
*   **Ticker.** Each line shows the time, an icon per kind and the summary.
    `agent_started` and `agent_finished` lines expand to show the
    description, the prompt excerpt and the answer excerpt. An open agent
    shows "running N min".
*   **Escaping.** All text is set with `textContent`. Links are drawn only for
    `http:` or `https:` URLs, with `rel="noreferrer"`.

### Skill and container

*   **`skills/live/SKILL.md`** (`/verk:live`). It runs
    `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/verk.py" live`, or `live stop` when
    the argument is `stop`, and gives the URL. Nothing else.
*   **`skills/verk/SKILL.md`** gets four changes, in step order:
    *   step 1 (arguments): the argument `live` does the same as `/verk:live`
        (D20);
    *   step 2 (preflight): right after `V state init`, run
        `V state set-session "${CLAUDE_SESSION_ID}"`; if it fails, continue
        (the brainstorm step records the session again) (D6);
    *   step 10 (stall): a note that `STALL_CHOICES` in
        `scripts/verk_live.py` mirrors the table, kept equal by a test;
    *   step 11 (PR): run `V state set-pr <url>` after `gh pr create`, and in
        the "already open" branch before `V state set phase=done`.
*   **`container/run`**, verk's script for running verk in a Docker container
    behind an outbound-only firewall, gets two changes:
    *   `start` adds `-p 127.0.0.1::7319`, so Docker picks a free host port
        bound to the host's loopback only;
    *   `attach` runs
        `docker exec -d "$name" python3 /opt/verk/scripts/verk.py live`
        after the firewall step and before it opens tmux. Running it again is
        safe because `verk.py live` reuses a running server.

    The firewall filters only outgoing traffic and allows replies, so
    connections on the published port work. Inside the container the server
    listens on `0.0.0.0`, so other containers on the Docker bridge network
    could also read it; it is read-only, so the impact is low.

## Risks & Mitigations

| Risk | Mitigation |
| :--- | :--- |
| Hook payload fields change or are missing | Every field is optional; missing ones are null; `manual-hook-payloads` checks each field on a real run |
| Nested agents carry another session id | Not logged (D32); CUJ 2 degrades to agents the main session spawned |
| A hook slows Claude Code in unrelated sessions | Matchers limit hooks to agent spawns, subagent ends and turn ends; the hook walks up folders without a subprocess and exits when no state file exists |
| An event write fails inside `verify` or a state command | `append_event` swallows every error and waits at most 1 s for the lock |
| False `silent` during long checks or agents | Open verify runs and agents raise the threshold to 60 min; the page always shows the last activity time |
| A missed silent run (hard kill with no events) | `silent` is computed from time since last activity, which needs no event |
| A compromised container serves hostile JSON | Size cap, JSON re-serialization, id regex, host headers, `textContent` rendering (D26) |
| DNS rebinding from a web page in the browser | Host header check, no CORS, GET only |
| Secrets in prompts, answers or error lines | One `redact()` over free text; output tails never leave the server |
| `.verk/old/` grows | One folder per rerun in the same repo; it lives in `.verk/`, which is git-excluded, and the owner can delete it |
| Two `/verk:live` starts at once | The second start finds the first through the health probe, or fails to bind and exits 1 with the port message |
| A development checkout keeps serving an old page | Reuse needs the same version; `verk.py live stop` then start replaces it |

## Alternatives Considered

### Alternative A: No server; verk.py rewrites a self-contained HTML file

*   **Pros**: no port, no lifecycle, no DNS rebinding.
*   **Cons**: the page changes only when verk.py runs, so `silent` can't be
    computed, and container runs can't be merged.
*   **Reason for Rejection**: it can't show a stuck or silent run, which is
    the first thing the page is for, and it can't include container runs.

### Alternative B: Per-tool-call hooks (PreToolUse/PostToolUse on every tool)

*   **Pros**: the most detail.
*   **Cons**: hundreds of ticker lines per run, and a Python process for every
    tool call in every session, including inside subagents.
*   **Reason for Rejection**: the per-call cost lands on every session on the
    machine, and the lines bury the few events that matter (D15).

### Alternative C: Read Claude Code's session transcripts

*   **Pros**: per-tool visibility, with no hooks.
*   **Cons**: the format is undocumented, and the transcripts contain secrets.
*   **Reason for Rejection**: an undocumented format can break without
    warning, and reading whole transcripts conflicts with never logging tool
    inputs whole.

### Alternative D: Server-sent events

*   **Pros**: lower latency.
*   **Cons**: one long-lived connection per tab on a thread-per-request
    server, plus reconnect logic.
*   **Reason for Rejection**: a 2-second poll with ETag is enough for a person
    glancing at the page, with less code (D8).

### Alternative E: Bind-mount a host folder into containers

*   **Pros**: the host reads container runs directly.
*   **Cons**: it gives a process running with bypassed permissions write
    access to host files.
*   **Reason for Rejection**: it breaks the container's isolation, which is
    the reason the container exists (D12).

### Alternative F: One page per container

*   **Pros**: simpler; no docker calls from the host server.
*   **Cons**: one URL and one browser tab per container, each with its own
    port to look up.
*   **Reason for Rejection**: the owner would have to track N tabs and N ports
    to see N runs, which defeats "see every run in one place" (D28).

### Alternative G: A node-and-edge SVG graph

*   **Pros**: a freer layout.
*   **Cons**: hand-written layout code, with no library allowed.
*   **Reason for Rejection**: the phases are a fixed sequence of seven, so a
    7-column grid shows the same flow with no layout code.

### Alternative H: Store the stall question and choices in state

*   **Pros**: the card shows exactly what was asked.
*   **Cons**: a state change and a skill change.
*   **Reason for Rejection**: the question's parts (failing ids, error lines,
    rounds run) are already on disk and the choices depend only on the
    reason, so they can be derived (D1).

## Non-Functional Requirements

*   **Security and privacy.** See Risks & Mitigations: loopback binding on the
    host, the Host header check, GET only, no CORS, a same-origin CSP, ids
    instead of paths, the file table as the complete read list, no output
    tails, and one `redact()`.
*   **Performance.** Hooks fire only on agent spawns, subagent ends and turn
    ends. Event logs are capped at about 2 MB per run (two files), and the
    run index at 200 files.
*   **Rollout and rollback.** State v3 backfills older files, so runs started
    by 0.4.0 resume. verk 0.4.0 reads a v3 file (see State v3). Removing the
    new hooks entries turns off the ticker's agent lines and leaves the rest
    working.

## Additional Resources

*   [verk's design](verk.md): State file, Plugin layout, Running in a
    container.
*   [Decisions file](build-the-live-view-described-in-users-u.decisions.md).
*   [Claude Code hooks reference](https://code.claude.com/docs/en/hooks),
    fetched 2026-12-13.

## Future Improvements

*   **More specific alarms.** `Notification` (permission prompts),
    `SessionEnd` and `StopFailure` (API or usage-limit errors) hooks could
    tell the owner why a run went quiet, at the cost of a hook that fires in
    every session (D25).
*   **Answering stalls from the page.** This needs a write path and
    authentication.
*   **Showing which file an implementer is changing**, for example with the
    `FileChanged` hook.

## Detailed Implementation Plan

### Phases

Each phase leaves the repo building and its tests passing.

1.  **verk.py core.** State v3, helpers, run index, events from every
    command, atomic verify writes, archive, `set-pr`; `tests/test_verk.py`
    updates; the State, Archive, Run index and Events tests. Gate: `build`,
    `tests`.
2.  **Hooks.** `verk.py hook`, `resolve_run`, the Stop hook change,
    `hooks/hooks.json`; the Hook tests. Gate: `tests`, `hook-quiet`.
3.  **Snapshot and server.** `scripts/verk_live.py` (snapshot, status,
    columns, stall card, server, federation); the Snapshot, Stall table,
    Server and Federation tests. Gate: `compile-live`, `tests-live`.
4.  **Lifecycle and page.** `live`, `live --foreground`, `live stop`,
    `scripts/live/index.html`; the Lifecycle tests. Gate: `live-server`,
    `live-lifecycle`.
5.  **Skills, container, docs, version.** `skills/live/SKILL.md`,
    `skills/verk/SKILL.md`, `container/run`, `plugin.json`, `README.md`,
    `docs/designs/verk.md`, `tests/MANUAL.md`. Gate: every check.

### Target Files to Create/Modify

#### 1. `scripts/verk.py` (Modify)

*   **Type / Scope**: Python CLI (stdlib only, Python 3.9).
*   **Proposed Changes**:
    *   **State.** `STATE_VERSION = 3`. Add `run_id`, `started_at`,
        `updated_at`, `finished_at` and `pr_url` (all `None`) to the backfill
        defaults. `save_state` sets `updated_at` and `version`. Setting the
        phase to `done` or `stopped` (`state set`, `answer-stall stop`) sets
        `finished_at`.
    *   **`state init`.** If `.verk/state.json` exists, archive as in
        State v3. Then set `run_id`, `started_at`, and `session_id` from
        `CLAUDE_CODE_SESSION_ID` if present; save; register the run in the
        run index; append `run_started` and `phase`.
    *   **`set-session`.** Give the state a `run_id` and `started_at` if it
        has none; register the run in the run index; append `session`.
    *   **New action `state set-pr <url>`.** Set `pr_url`, append
        `pr_opened`.
    *   **Events.** Each command appends the kinds in the Event log table:
        `state set` (`phase`), `set-stall` and `stall` (`stall_raised`),
        `answer-stall` (`stall_answered`, plus `phase` for `stop`),
        `set-freeze` (`freeze`). `run_plan(plan, root, mode, state,
        on_check=None)` calls `on_check("started" | "finished", check,
        result)` once per check (not per metric run); `verify` and `baseline`
        pass a callback that appends `check_started` and `check_finished`,
        and append `verify_started` and `verify_finished` around it.
    *   **New helpers.**
        *   `atomic_write(path, text)`: the mkstemp + `os.replace` code from
            `save_state`, now used by `save_state`, `verify`, `baseline`,
            the run index and `live.json`.
        *   `verk_home()`: `$VERK_HOME` or `~/.verk`.
        *   `now_iso()`: UTC time as `YYYY-MM-DDTHH:MM:SSZ`.
        *   `redact(text, limit)`: masks secrets and truncates, as in Event
            log.
        *   `append_event(repo_dir, kind, summary, **fields)`: as in Event
            log, never raises.
        *   `register_run(state, repo)`: writes
            `verk_home()/runs/<run_id>.json` for `os.path.realpath(repo)`,
            prunes beyond 200 on init, never raises.
        *   `resolve_run(event)`: as in Hooks.
    *   **New command `hook`.** As in Hooks.
    *   **`stop_decision` and `cmd_stop_hook`.** As in Hooks.
    *   **New command `live`** (`[stop]`, `--port`, `--foreground`). It adds
        the script's folder to `sys.path`, imports `verk_live` and calls
        `verk_live.main(args)`. verk_live imports verk.py as the module
        `verk`, which loads a second copy when verk.py runs as `__main__`;
        that is harmless because verk_live uses only constants and pure
        helpers from it. The hook path never imports `verk_live`.

#### 2. `scripts/verk_live.py` (Create)

*   **Type / Scope**: Python module (stdlib only, Python 3.9), imported only
    by `verk.py live` and the tests.
*   **Proposed Changes**:
    *   `STALL_CHOICES` and `stall_choices(reason)`, as in Snapshot and
        status.
    *   `read_index(home)`, `snapshot(repo, now)`, `summary(snap)`,
        `status(state, events, last_activity, now)`,
        `columns(repo, state, status)`, `stall_card(repo, state)`,
        `parse_decisions(text)`, `evidence(repo)`,
        `read_events(repo, limit)` and `open_items(events)`.
    *   `discover_containers()` with a 5-second cache, and
        `reset_discovery()`.
    *   `make_server(host, port, home)` returning a `ThreadingHTTPServer`
        whose handler applies the Host check, the GET routes, the ETag and
        the headers; tests run it in a thread.
    *   `serve(port)`: chooses the host, calls `make_server`, writes
        `live.json`, prints the start line, installs the SIGTERM handler and
        runs `serve_forever()` in the main thread.
    *   `start(port)`: the reuse, replace and detach steps in Lifecycle.
    *   `stop()`.
    *   `main(args)`: dispatches to `serve`, `start` or `stop`.
    *   It imports `PHASES`, `UNATTENDED_PHASES`, `redact`, `verk_home`,
        `now_iso` and the backfill defaults from verk.py.

#### 3. `scripts/live/index.html` (Create)

*   **Type / Scope**: static page, with inline CSS and JS.
*   **Proposed Changes**: the dashboard, flow view, stall card, evidence card
    with SVG sparklines, decisions strip and ticker, as in the Technical Plan.
    The `<title>` and header contain `verk live`. Suggested palette:
    background `#101418`, cards `#182028`, accent `#2bb3a3`, amber
    `#e0a030`, red `#e5534b`.

#### 4. `hooks/hooks.json` (Modify)

*   **Type / Scope**: plugin hooks config.
*   **Proposed Changes**: keep the Stop entry. Add `PreToolUse` (matcher
    `Agent|Task`) and `SubagentStop` entries, each running
    `python3 "${CLAUDE_PLUGIN_ROOT}"/scripts/verk.py hook` with
    `"timeout": 5`.

#### 5. `skills/live/SKILL.md` (Create)

*   **Type / Scope**: plugin skill (`/verk:live`).
*   **Proposed Changes**: front matter with `name: live`, a description and
    `argument-hint: "[stop]"`. The body runs `verk.py live` (or `live stop`)
    and replies with the URL, or with the error line.

#### 6. `skills/verk/SKILL.md` (Modify)

*   **Type / Scope**: skill text.
*   **Proposed Changes**: the four changes in "Skill and container", in step
    order 1, 2, 10, 11.

#### 7. `container/run` (Modify)

*   **Type / Scope**: Bash.
*   **Proposed Changes**: `start` publishes `-p 127.0.0.1::7319`; `attach`
    starts the live server with `docker exec -d` before opening tmux. The
    usage header is unchanged, so `usage()`'s line range stays.

#### 8. `.claude-plugin/plugin.json` (Modify)

*   **Type / Scope**: manifest.
*   **Proposed Changes**: `version` becomes `0.5.0` (D22).

#### 9. `tests/test_verk.py` (Modify)

*   **Type / Scope**: unit tests.
*   **Proposed Changes**:
    *   Add `RepoTest.env(**extra)`: a copy of `os.environ` with
        `VERK_PLUGINS_FILE`, `VERK_HOME` set to a temp folder, and
        `VERK_CONTAINER` and `CLAUDE_CODE_SESSION_ID` removed, plus `extra`.
        `run_verk`, `StopHookTest.hook` (L557) and
        `StopHookTest.test_set_session_from_env_and_placeholder`
        (L615-623) all use it.
    *   Change assertions that expect `version: 2` to expect `version: 3`.

#### 10. `tests/test_live.py` (Create)

*   **Type / Scope**: unit and HTTP tests (unittest, stdlib). It reuses the
    `RepoTest.env()` pattern and adds `scripts/` to `sys.path` to import
    `verk_live`. Server tests set `PATH` to a folder without `docker`,
    except the Federation test.
*   **Proposed Changes**:
    *   **State.** v3 fields at init; backfill of a v2 file (`run_id` stays
        null on load; `version` becomes 3 on save); `finished_at` on stop and
        done; `set-pr`.
    *   **Archive.** A second init moves the earlier files into
        `.verk/old/<stamp>/`.
    *   **Run index.** Init and set-session write one file; `VERK_HOME` is
        honoured; re-registering overwrites; prune to 200; an unwritable home
        still exits 0.
    *   **Events.** Each command writes its kind; verify writes one
        `check_started` and one `check_finished` per check, including a
        metric check with 3 runs; rotation at 1 MB; a torn last line is
        skipped; a line built from non-ASCII 600/800-character excerpts stays
        ≤ 4096 bytes; secrets are redacted (`ghp_…`, `sk-ant-…`, `token=…`)
        and a 40-character git SHA is not; no state file means no event and
        no `.verk/`.
    *   **Hook.** PreToolUse `Agent` writes `agent_started` with description
        and prompt excerpts; `TaskCreate` writes nothing; another session
        writes nothing; a non-verk cwd writes nothing; bad JSON prints
        nothing and exits 0; SubagentStop writes `agent_finished`, with
        `answer: null` when `last_assistant_message` is missing; the Stop
        hook still blocks and writes `turn_end`.
    *   **Snapshot** on fixture trees: each status, including `silent` with
        and without an open agent or verify run and an attended run idle for
        3 hours; the column looks for each phase; an empty repo gives `na`;
        a target stall gives `done` or `running` with `badge: "evaluation"`
        and no alarm; the `stopped` column; the stall card's `rounds_run`,
        `failing` and `question`; decisions ordering and evidence links;
        evidence base and latest and metric by round; no `stdout_tail` or
        `stderr_tail` anywhere in the JSON; a broken JSON file gives an
        `errors` entry, not an exception.
    *   **Stall table.** Parse step 10's table in `skills/verk/SKILL.md`:
        take backticked reasons, map `<...>` to `*`, take the double-quoted
        strings in the choices cell; compare with `STALL_CHOICES` minus
        `target` and the fallback.
    *   **Server** (`make_server` in a thread on port 0): `/api/health`, `/`,
        `/api/runs` and `/api/runs/<id>` respond; an unknown id and an id
        with `..` give 404; a bad Host gives 403; POST gives 405; a repeated
        `/api/runs` with its ETag gives 304.
    *   **Federation.** A second server runs as a subprocess
        (`verk.py live --foreground --port 0` with its own `VERK_HOME` and a
        registered fixture run); a fake `docker` script on `PATH` names a
        container and returns that port; after `reset_discovery()`, the
        host's `/api/runs` lists the run with the `c-` prefix and proxies its
        snapshot; a reply over 2 MB is dropped.
    *   **Lifecycle.** `live --port 0` detached prints one-line JSON with
        `url`; `live --port <that port>` prints `"reused": true`;
        `live stop` prints `stopped`, then `not-running`.

#### 11. `tests/MANUAL.md` (Modify)

*   **Type / Scope**: manual test checklist.
*   **Proposed Changes**: add a "Live view" scenario with the four manual
    checks from the Verification Plan.

#### 12. `README.md` (Modify)

*   **Type / Scope**: docs.
*   **Proposed Changes**: add a "Live view" section under Usage:
    `/verk:live`, the URL, what the page shows, `/verk:live stop`, container
    runs on the same dashboard, and that the page is read-only. Mention the
    new hooks and what they log.

#### 13. `docs/designs/verk.md` (Modify)

*   **Type / Scope**: design doc of verk itself.
*   **Proposed Changes**: update "State file" to v3 (listing every key),
    "Plugin layout" to add `skills/live/`, `scripts/verk_live.py`,
    `scripts/live/index.html` and the new hooks, and "Running in a container"
    to add the published port and the server started by `attach`. Link this
    design.

### Verification Plan

```json
{"checks": [
  {"id": "build", "command": "python3 -m py_compile scripts/verk.py", "timeout_s": 120,
   "baseline": true},
  {"id": "tests", "command": "python3 -m unittest discover -s tests 2>&1", "timeout_s": 900,
   "baseline": true, "fail_regex": "^(?:FAIL|ERROR): (.+)$", "count_regex": "Ran (\\d+) tests"},
  {"id": "compile-live", "command": "python3 -m py_compile scripts/verk_live.py && test -s scripts/live/index.html",
   "timeout_s": 60},
  {"id": "tests-live", "command": "out=$(python3 -m unittest discover -s tests -p 'test_live.py' 2>&1); rc=$?; echo \"$out\"; test $rc -eq 0 && echo \"$out\" | grep -Eq '^Ran [1-9][0-9]* tests'",
   "timeout_s": 600},
  {"id": "live-server", "command": "h=$(mktemp -d); VERK_HOME=$h python3 scripts/verk.py live --foreground --port 0 > $h/out 2> $h/err & pid=$!; trap 'kill $pid 2>/dev/null' EXIT; for i in $(seq 100); do grep -q url $h/out 2>/dev/null && break; sleep 0.1; done; url=$(python3 -c 'import json,sys; print(json.loads(open(sys.argv[1]).readline())[\"url\"])' $h/out) && curl -fsS $url/api/health | grep -q '\"verk-live\"' && curl -fsS $url/ | grep -q 'verk live' && curl -fsS $url/api/runs | python3 -c 'import json,sys; assert \"runs\" in json.load(sys.stdin)' && test \"$(curl -s -o /dev/null -w '%{http_code}' -H 'Host: evil.example' $url/api/health)\" = 403",
   "timeout_s": 60},
  {"id": "live-lifecycle", "command": "h=$(mktemp -d); export VERK_HOME=$h; trap 'python3 scripts/verk.py live stop >/dev/null 2>&1' EXIT; a=$(python3 scripts/verk.py live --port 0) && echo \"$a\" | grep -q '\"reused\": false' && p=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))[\"port\"])' $h/live.json) && python3 scripts/verk.py live --port $p | grep -q '\"reused\": true' && test \"$(python3 scripts/verk.py live stop)\" = stopped",
   "timeout_s": 60},
  {"id": "hook-quiet", "command": "d=$(mktemp -d); out=$(cd $d && echo '{\"hook_event_name\":\"PreToolUse\",\"tool_name\":\"Agent\",\"session_id\":\"x\",\"cwd\":\"'$d'\",\"tool_input\":{\"subagent_type\":\"Explore\",\"prompt\":\"p\"}}' | python3 $OLDPWD/scripts/verk.py hook); test $? -eq 0 && test -z \"$out\" && test ! -e $d/.verk",
   "timeout_s": 30},
  {"id": "manual-dashboard", "manual": "Run /verk:live and open the URL during a real verk run in its review or implement phase. Within 5 s the dashboard lists the run with the status and column that the Status rules and Column rules give for its .verk/state.json; its flow view shows seven numbered columns with 02-06 outlined as unattended, a decisions strip, an evidence card, and a ticker that shows a new event within 5 s of it being written."},
  {"id": "manual-hook-payloads", "manual": "During a real run in its draft or review phase, open .verk/events.jsonl and check that agent_started lines carry agent_type, description, prompt and (for agents spawned by the synthesizer) parent_type, and that agent_finished lines carry agent_type, agent_id and answer. If agents spawned by the synthesizer have no lines, record that they are missing, then run one such spawn with a temporary debug hook that prints the payload's session_id, and record whether it differs from state.session_id."},
  {"id": "manual-stall-card", "manual": "Make a throwaway run stall with reason repeat (a plan check that always fails the same way for three rounds). Within 5 s the flow view shows the stall card in red with the failing check id, its first error line, '3 rounds run' and the choices Hint and continue, More rounds and Stop; after answering in the Claude session, the card disappears within 5 s."},
  {"id": "manual-container", "manual": "Rebuild the image, run container/run start <owner/repo> on a throwaway repo, start a run, then open the host dashboard: the container's run appears, marked with the container name, and its flow view works. A container created before this version is listed as 'no live port'."}
]}
```
