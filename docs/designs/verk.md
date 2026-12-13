# verk

*   **Author:** u840903
*   **Status:** Proposed
*   **Date:** 2026-12-09
*   **Revised:** 2026-12-13, support for existing repositories (v0.2.0);
    a Stop hook that enforces the autonomy rule (v0.3.0); web research for
    technology choices (v0.4.0)

--------------------------------------------------------------------------------

## Overview

verk is a Claude Code plugin with one skill, `/verk`. It takes a feature idea
to an open pull request whose tests and Verification Plan checks pass. The
user is involved at the start, and again only if the run stalls.

verk works in an empty repository and in an existing codebase. In an
existing codebase it first maps the code and runs the repo's own build and
test commands while the user is still present. It measures a baseline before
it writes code, and it only opens a PR when nothing that worked on the base
branch is broken. When the goal is a measured target, such as a performance
budget, and verk can't reach it, it opens a draft PR that reports the
measurements instead of a PR that claims success.

The user runs `/verk <prompt>` inside a git repository, using the
same prompt they would give `egm-brainstorm`. verk runs EGM's brainstorm
step, and the user answers its questions. After the user confirms the
brainstorm brief, verk asks nothing more. It writes a design document, has
it reviewed by EGM reviewer agents that haven't seen the drafting
conversation, applies one round of fixes from their findings, writes the
code and tests on a new branch, and keeps fixing until a scripted check
passes. Then it opens a pull request.

verk builds on the Elephant-Goldfish Model (EGM) plugin
(`github.com/google/elephant-goldfish-model`), version 0.2.0. EGM provides
the brainstorm, design and review method and its reviewer agents. Its main
flow (brainstorm, draft, review) ends at a reviewed design document. Its
`egm-lite` skill has an implementation protocol, but that protocol halts for
the user whenever progress stalls (see Alternatives). verk adds an
unattended path from the brief to a PR: answering EGM's questions without a
human, implementing, verifying and opening the PR.

**Terms used in this document:**

*   A **gate** is a point in an EGM skill where it stops and waits for a human
    answer, usually a single-choice question. EGM's own terms (PROPOSE FIX,
    CONTEST, ESCALATE, presets) are defined in its skill files.
*   **Auto mode** is a Claude Code permission mode in which a classifier
    approves or refuses each tool call instead of prompting the user. The user
    turns it on in the session, for example with Shift+Tab. When it's active,
    Claude Code tells the model so in the conversation.
*   **bruk** is the user's personal Claude Code plugin (`u840903/bruk`). It
    is planned to hold coding conventions in an invoked skill at
    `skills/conventions/`: a `SKILL.md` plus one file per language.
*   A **fingerprint** identifies one failing check: its id, its exit code and
    its first error line, with run-specific details removed.
*   The **repo kind** is `empty` (only the files listed in Phase 0 check 3) or
    `existing` (anything else).
*   The **baseline** is what the Verification Plan's checks report on the
    base branch's code, before verk changes it: which existing checks pass,
    which tests already fail, and the starting value of each metric.
*   A **metric check** runs a command several times, reads a number from its
    output, and passes when the median meets a target.
*   A **manual check** describes a check that needs a person or hardware verk
    can't drive, such as a 120 Hz display. verk never runs it. The PR lists it
    for the user to do.
*   The **decisions file** is `docs/designs/<slug>.decisions.md`. It logs
    every choice verk made without the user. (v0.1.0 wrote it to
    `DECISIONS.md` at the repo root.)
*   The **scope** is the list of paths a run may change. In a monorepo it
    keeps a run inside one package.

## The Problem

Going from an idea to code with EGM stops for a human answer at every step.
Brainstorm, draft and review each have gates, often one question at a time,
and egm-draft asks for approval after every section. Drafting and reviewing
this design took over thirty answers in the author's own session. Most of
those answers followed from the brief and from the author's standing
preferences. After the design is approved, implementation is another
attended step.

The user wants to take part only in the brainstorm, where problem and scope
are decided, and then leave. When they come back, they want one of two
things: a PR whose checks pass and that lists every decision made without
them, or one clear question explaining why the run is stuck.

Unattended gates have a cost: the model approves its own design. verk can't
remove that cost. It can make it visible. Every choice verk makes is written
down with the options and the reason, so the user reviews those choices in
the PR rather than in real time.

## Goals

*   **One attended phase.** After the user confirms the brainstorm brief, a
    run needs no human input unless it stalls.
*   **Code checked by a script.** A run ends with a PR whose Verification Plan
    checks pass when run by `verk.py verify`, a script, not by the agent that
    wrote the code.
*   **Choices are researched, not recalled.** When verk chooses a library,
    framework, language, service or version on the user's behalf, it checks
    what is current on the web first, and logs the sources with the choice.
*   **Every autonomous decision is visible.** The PR includes the decisions file.
    Each entry names the gate, the options, the choice, and its source.
*   **Runs can be resumed.** Progress is saved to a state file, so a run
    interrupted by a closed session or a stall can continue in a new session.
*   **Runs are capped.** A cap of 10 implementation rounds stops a run that
    isn't converging. The user can raise it by 5 when asked at a stall.
*   **Reuse, not copies.** verk uses EGM's installed skills, agents, templates
    and standards. Its one EGM-derived file is a short gate table.
*   **Existing code keeps working.** In an existing repo, a check that passed
    on the base branch must pass in the PR. A test that already failed on the
    base branch doesn't block the run, and a new failure does. The number of
    tests that run never drops.
*   **Honest outcomes.** A PR never claims more than the checks showed. Checks
    verk couldn't run are listed as manual. A missed measured target ends in a
    draft PR with the numbers, not a stall the user must answer.

## Non-Goals

*   **Fixing the base branch.** Tests that already fail on the base branch are
    recorded and reported, not fixed.
*   **Hardware and human checks.** verk doesn't drive real displays, GPUs
    needing a headed browser, devices or people. Such checks are manual checks
    in the PR.
*   **Repos that need the user's machine to build.** A dependency outside the
    repo (for example `file:../other-checkout`) works on the host and fails in
    the container. verk finds this at preflight and reports it. It doesn't
    work around it.
*   **Drift checking.** `egm-drift-report` is not part of v1's definition of
    done.
*   **Merging or deploying.** verk opens the PR and stops.
*   **Acting on PR review comments.** Iterating after the PR exists is out of
    scope.
*   **Writing the conventions.** verk reads bruk's conventions files but
    doesn't define them. Until they exist, most design choices will be logged
    judgment calls.
*   **Changing or forking EGM.** verk doesn't edit EGM's files or ship
    modified copies of its skills.
*   **Bypassing permission checks on the host.** On the user's machine verk
    requires auto mode and checks for it at preflight. It runs in bypass mode
    only inside its own container (see "Running in a container").
*   **Other deferred items:** several features per run, configurable stall
    thresholds, notifications outside the session, and Claude Cowork support.

## Open Questions

None. Testing verk end to end is settled as a manual checklist
(`tests/MANUAL.md`). A scripted test is a Future Improvement.

## Critical User Journeys (CUJs)

### CUJ 1: Idea to PR in an empty repo

*   **Given**: A GitHub repo cloned locally that is empty (see
    Phase 0). EGM is installed and enabled. The session is in auto mode. `gh` is
    logged in.
*   **When**: The user runs `/verk a CLI that converts CSV files to JSON`,
    passes preflight, answers brainstorm's questions, confirms the brief, and
    walks away.
*   **Then**: When the user comes back there is an open PR from a `verk/<slug>`
    branch. It contains the design doc, the decisions file, the code and the tests.
    The PR description starts with a short summary, then the decisions to
    review, then a table of passing checks. The session's last message links
    the PR.

### CUJ 2: Stall, then resume

*   **Given**: A run in the implementation phase. The identical set of failing
    checks has come back 3 rounds in a row.
*   **When**: verk detects the stall.
*   **Then**: verk saves its state and asks one question in the session. The
    question names the failing checks, their first error lines and the rounds
    run. The choices are "Hint and continue", "More rounds" and "Stop". If the
    session was closed, the user opens a new session in the repo and runs
    `/verk resume`. verk reads `.verk/state.json` and asks the same question
    again.

### CUJ 3: Preflight refuses to start

*   **Given**: Auto mode is off, or the working tree has uncommitted changes,
    or EGM isn't installed and enabled.
*   **When**: The user runs `/verk <prompt>`.
*   **Then**: verk stops before brainstorm, while the user is still there. It
    names the failed check and its fix: turn on auto mode; commit or stash;
    install or enable EGM. It creates no files and no branch. If only the EGM
    version differs from the one the gate table was written for, verk asks
    whether to proceed instead of stopping.

### CUJ 4: A change in an existing codebase

*   **Given**: A clone of a monorepo of WebGL art pieces with no tests. Its
    `CLAUDE.md` says to work only inside the named piece. `npm run build`
    builds it. The other preflight conditions of CUJ 1 hold.
*   **When**: The user runs `/verk make piece 001-maze rebuild without a
    visible stall when settings change`.
*   **Then**:
    - Before brainstorm, verk maps the code into `.verk/codebase.md` and runs
      the build and test commands it found on the base branch. It shows the
      result in one line, for example "base branch: `npm run build` passes;
      no tests found".
    - Brainstorm runs with the map as context. The user sets the scope to
      `creations/001-maze/`.
    - The design's Verification Plan has the build as a baseline check, new
      tests, a metric check for the longest frame after a rebuild, and a
      manual check for frame pacing on the user's 120 Hz display.
    - verk measures the metric on the base code before optimizing it. The PR
      shows the baseline and final values, confirms that nothing outside
      `creations/001-maze/` changed, and lists the manual check as a task for
      the user.

### CUJ 5: A measured target that isn't reached

*   **Given**: A run in an existing repo whose only failing checks are metric
    checks, and the same misses have come back 3 rounds in a row (or the
    round cap is reached).
*   **When**: verk detects this.
*   **Then**: verk doesn't ask a question. It opens a **draft** PR titled
    "Evaluation: <design title>", with a table of the baseline and each
    round's median for every metric, and the code from the last round. The
    user decides whether the change is worth keeping. Closing the draft PR
    is how they reject it.

### CUJ 6: The base branch doesn't build where verk runs

*   **Given**: An existing repo whose `npm install` needs a sibling checkout,
    run in verk's container.
*   **When**: Preflight runs the repo's own commands on the base branch.
*   **Then**: verk shows the failing command and its first error line, and asks
    "Proceed anyway" or "Stop", while the user is still present.

## Technical Plan (Architecture)

### Decisions made while drafting

| Decision | Choice |
| :--- | :--- |
| How verk drives EGM | Follow EGM's SKILL.md files in the main thread. One general rule plus a short table of fixed answers replaces EGM's human gates. |
| Locating EGM and bruk | Read `installPath` and `version` from Claude Code's plugin registry, `~/.claude/plugins/installed_plugins.json`. |
| Conventions | bruk's `skills/conventions/SKILL.md` and `<language>.md`, read as plain files from bruk's `installPath`. A notice is shown if either is missing. |
| Stall | Defined once, in "Stalls and resume". |
| Permissions | Auto mode is required. A refused command leads to a stall. |
| Technology choices | A read-only `verk-researcher` subagent researches them on the web and returns a recommendation with fetched, dated sources. verk decides and logs the sources. |
| Enforcing the autonomy rule | A Stop hook sends the running session back to work if it tries to end its turn in an unattended phase without an open stall. |
| Verification | A script (`verk.py verify`) runs the design doc's checks. |
| Existing repos | Allowed. The repo kind (`empty` or `existing`) is detected at preflight and stored in state. |
| Understanding existing code | A read-only scan writes `.verk/codebase.md` before brainstorm. Every EGM step gets it as context. EGM's code-reading reviewers check the design against the code itself. |
| Existing tests | Baseline, no new failures (owner decision). Checks marked `baseline` run on the base code first; only new failures block the run. |
| Measured targets | Metric checks take the median of several runs. A target is absolute, or relative to the baseline value. |
| Measuring before optimizing | A plan may name a measurement harness. verk builds it first, takes the baseline with it, then optimizes. |
| Missed target | A draft "Evaluation" PR with the numbers, not a stall question. |
| Checks verk can't run | Written as manual checks and listed in the PR as tasks for the user. |
| Monorepos | An optional `scope` path list in the Verification Plan. A change outside it fails the round. |
| Decisions file location | Moved from `DECISIONS.md` at the root to `docs/designs/<slug>.decisions.md`, so two verk PRs in one repo don't collide. |

### Phases

A run goes through seven phases. Only the first two are attended.

```text
 attended                         unattended
 ───────────────────────────────  ─────────────────────────────────────────────
 0 Preflight ─▶ 1 Brainstorm ─▶ 2 Draft ─▶ 3 Review+Resolve ─▶ 4 Freeze
                (user answers)   (EGM, gates answered by verk)       │
                                    │            │                   ▼
                                    └── stall ───┴──┐   5 Implement loop
                                                    │   implementer subagent
                                                    │          │
                                                    │   verk.py verify ◀── fix
                                                    │          │
                                                    ▼          ├── fail ──▶ next round
                                      ask user ◀────────── stall
                                      (hint / more ─▶ back to loop; stop)
                                                               │
                                                             pass ─▶ 6 Pull request
```

| Phase | `phase` value | Runs in | Writes | Ends when |
| :--- | :--- | :--- | :--- | :--- |
| 0 Preflight | `preflight` | main thread, attended; a scan subagent in existing repos | branch, `.verk/state.json`; in existing repos `.verk/codebase.md` and `.verk/probe/verify.json` | all checks pass, or verk stops |
| 1 Brainstorm | `brainstorm` | main thread, attended | `.verk/egm/concepts_brief.md` | the user confirms alignment in egm-brainstorm Step 4.1 |
| 2 Draft | `draft` | main thread | `docs/designs/<slug>.md`, the decisions file | design doc saved |
| 3 Review+Resolve | `review` | main thread + EGM reviewer agents | reports in `.verk/egm/`, fixed design doc, the decisions file | one resolve pass done |
| 4 Freeze | `freeze` | main thread + `verk.py verify` | one commit, `freeze_commit` in state; in existing repos the baseline in `.verk/rounds/0/` | design doc and decisions committed, baseline recorded |
| 5 Implement loop | `implement` | implementer subagent + `verk.py verify` | code, tests, the decisions file, commits, `.verk/rounds/<n>/` | verify passes, a metric-only stall (`target`), or another stall |
| 6 Pull request | `pr` | main thread | pushed branch, PR (a draft PR after `target`) | PR opened, then `done` |

### Phase 0: Preflight

Preflight runs while the user is present. It checks, in order:

1.  **Permissions.** Either `VERK_CONTAINER=1` is set, which only verk's
    container does, or auto mode is active. For auto mode, the model looks for
    Claude Code's auto-mode notice in its own context, since a skill can't
    query the permission mode. If neither holds, verk stops and asks the user
    to turn on auto mode or use the container.
2.  **The repo is ready.**
    - The working directory is a git repo with a clean working tree.
    - `origin` is a GitHub remote: `gh repo view` succeeds.
    - `gh auth status` succeeds.
3.  **The repo kind.** The repo is `empty` if every tracked file matches the
    allowlist below, and `existing` otherwise:
    - root-level `README*`, `LICENSE*`, `.gitignore`, `.gitattributes` and
      `.editorconfig`;
    - anything under `.github/`.

    This is the only definition of "empty" in this document. Both kinds
    continue. The kind is stored in state and decides the existing-repo steps
    below and the extra Verification Plan rules.
4.  **EGM is available.**
    - EGM is in the registry, and the `egm:egm-zoom-out` agent type is
      available in the session (which shows the plugin is enabled).
    - If its version differs from `egm_version` in the gate table, verk asks
      whether to proceed with an untested EGM version.
5.  **Conventions are located.** If bruk is in the registry, verk records
    `<bruk.installPath>/skills/conventions/` as the conventions directory.
    If bruk or the directory is missing, verk shows a one-line notice and
    continues.

verk then computes the slug from the user's prompt and picks the base branch:

- If the repo has no commits, verk asks once whether it may create and push an
  empty initial commit on `main`. Declining stops verk.
- Otherwise it reads the default branch from GitHub.

It creates the branch `verk/<slug>` from the base branch, whatever was
checked out before, including a detached HEAD. It adds `.verk/` to
`.git/info/exclude` (only if the line isn't there already), so working files
never reach the PR and `.gitignore` isn't touched. Finally it initializes
`.verk/state.json`.

#### Existing repos: scan and probe

In an `existing` repo, two more steps run before brainstorm, while the user
is still present.

**Scan.** One read-only subagent (Claude Code's `Explore` type) reads the
repo and reports back. The main thread writes the report to
`.verk/codebase.md`. It has these sections:
- **Stack and layout:** languages, frameworks, packages, the main entry
  points, and, in a monorepo, its units (for example `creations/<name>/`).
- **Repo instructions:** every rule from the repo's own instruction files
  (`CLAUDE.md`, `AGENTS.md`, `CONTRIBUTING.md`, nested `CLAUDE.md` files),
  quoted with file and line.
- **Commands:** how to install, build, test, lint and run, taken from
  manifests, scripts and docs, never invented. Each comes with how to tell
  that it worked.
- **Tests:** the test runner, where the tests live, and roughly how many
  there are. "None found" is a valid answer.
- **Environment needs:** anything a fresh machine lacks: dependencies outside
  the repo, services, secrets, GPUs, displays, browsers, tools such as
  `ffmpeg`.
- **Open points:** what the scan couldn't tell.

The scan is input, not truth. In an attended EGM run on an existing
codebase, reviewers that read the code corrected several of the agent's own
claims about it. EGM's reviewers
read the code itself and correct the design (see Phases 1 to 3).

**Probe.** From the scan's Commands, the main thread writes
`.verk/probe/plan.json`, which has the same format as a Verification Plan, with
the install, build and test commands. It runs them with `verk.py verify --plan
.verk/probe/plan.json .verk/probe/verify.json` and shows the result in one
line per command. If every command passes, verk continues. If any fails, verk
asks once:
- **Proceed anyway**, for example when the tests already fail on the base
  branch. The failure is recorded and later becomes part of the baseline.
- **Stop**, when the environment is wrong, for example a dependency outside
  the repo in the container. verk names the failing command and its first
  error line, and leaves the branch and state in place so `/verk resume` can
  start brainstorm after the user fixes it.

The probe runs before brainstorm because the user is still there. A broken
environment found after the user has left would end the run with nobody to
fix it.

### Phases 1 to 3: running EGM's skills

EGM's skills can't be started with the `Skill` tool. verk reads each
`SKILL.md` from EGM's `installPath` and follows it in the main thread.
Before each skill it reads EGM's `docs/claude.md`, as every EGM skill asks.
It resolves paths in EGM's files the way EGM's `docs/claude.md` says:
- `${CLAUDE_PLUGIN_ROOT}` is EGM's `installPath`.
- Bare paths starting with `agents/`, `resources/` or `docs/` resolve against
  EGM's `installPath`. Bare `references/` paths resolve against the invoked
  skill's folder.
- Markdown links resolve against the folder of the file that contains them.

**Artifact directory.** EGM honors an `EGM artifact directory:` line only
when it appears in the user's prompt or an instructions file, and its
synthesizer only sees it if its task names it. So verk does three things:
- it names `.verk/egm` in every reviewer and synthesizer task;
- it includes the line when it starts each EGM skill;
- after each phase, it checks that the expected file exists. A missing
  brief after Phase 1 is reported to the user, who is still present. A
  missing file after Phase 2 or 3 stalls the run with `egm:<phase>`.

**Codebase context.** In an `existing` repo, verk adds the line `Codebase
summary: .verk/codebase.md (read it; verify claims against the code)` when it
starts each EGM skill, names the file in every reviewer and synthesizer task,
and passes it as egm-review's `GoldfishContext` instead of "no additional
context". Reviewers still read the code, so they can correct the summary.

**Phase 1 (Brainstorm)** runs as EGM wrote it, with the user's prompt. The
user answers all its questions, including the readiness gate and the
alignment check in Step 4.1. In an `existing` repo, verk also makes sure
brainstorm settles three things with the user before the alignment check,
and asks them itself if brainstorm didn't:
- the **scope**: the paths the run may change, or "the whole repo";
- the **measured target**, if the goal is one (for example performance): the
  metric, how to measure it, and whether the target is absolute or an
  improvement over the baseline;
- what to do with a feature that can't reach its target, if that's a
  possibility (for example "remove it").

These answers go into the brief, so later gates answer from it with source
`brief`. verk doesn't show the Step 4 hand-off gate. It
takes "Proceed to egm-draft (Initialize formal design document)" and
continues to Phase 2 in the same turn, without telling the user to run
anything. That is the last time the user is involved in a normal run.

**Phases 2 and 3** follow `egm-draft`, then `egm-review` with
`Step: uninterrupted` and the context above, then `egm-resolve` on the
Blockers and Majors from the consolidated report.

#### The autonomy rule

From Phase 2 to the PR, verk acts as the author of the design. One general
rule replaces EGM's human gates:

> Never present an EGM gate to the user. Answer it, log any choice, and
> continue in the same turn. Never end the turn between the start of Phase 2
> and either the PR or a stall question.

In Claude Code, ending a turn means waiting for a human, so a turn that ends
early stalls the run with nobody watching. The rule names the EGM rules it
overrides:
- "Author Decides Architecture" (egm-draft constraint 13);
- "Explicit Consensus Gates", "ONE QUESTION AT A TIME" and "Contradiction
  Auditing" (EGM `resources/execution_instructions.md`);
- egm-resolve Step 4's "yield ... calling zero tools ... go idle".

EGM's other rules still apply: artifact-first output, plain English,
stress-testing, and no production code before Phase 5. verk re-reads this rule
before each EGM gate, so a compaction in the middle of a phase doesn't drop it.

**Why the rule needs enforcing.** Claude Code's documentation says that auto
mode "nudges Claude to keep working without stopping for clarifying
questions, though Claude still asks when your prompt or a skill explicitly
relies on it". EGM's skills rely on asking explicitly, and they allow a
question in plain chat. A plain-chat question ends the turn, and the session
then waits for a person. The question tool is no better: it is on the list of
"actions no mode auto-approves", including bypass mode, and "questions stay
open until you answer them" by default.

**The Stop hook.** verk ships a `Stop` hook (`hooks/hooks.json`) that runs
`verk.py stop-hook` whenever the main agent finishes responding. It returns
`{"decision": "block", "reason": ...}`, which Claude Code documents as
"prevents Claude from stopping", only when all of these hold:
- the repo has `.verk/state.json`;
- the hook's `session_id` equals the `session_id` verk recorded when it took
  over, so another session in the same repo is never blocked;
- the phase is `draft`, `review`, `freeze`, `implement` or `pr`;
- no stall is open. A stall question is the one time the run should wait.

The reason tells the model to answer the gate itself, as `gates.md` says, and
continue. It names `gates.md`, the skill and `verk.py` by absolute path: the
session's working directory is the target repo, and a live test showed a
model searching the target repo for a relative `skills/verk/...` path. It also names the two ways out: record a stall, or, only if the
user asked in the conversation, set the phase to `stopped`. Any error in the
hook lets the turn end, so a broken state file can't trap a session. Claude
Code's own cap also applies: "after stop hooks have continued the turn eight
times in a row, Claude Code overrides the next block and ends the turn", and
the count "resets each time Claude calls a tool". A model that keeps stopping
without doing any work gets eight reminders and then stops, as it would
without the hook. A user interrupt doesn't fire the Stop hook, so the user can
always take over.

verk records the session with `verk.py state set-session
"${CLAUDE_SESSION_ID}"` when brainstorm ends and again on `/verk resume`. If
the placeholder isn't substituted, it uses `CLAUDE_CODE_SESSION_ID` from the
environment.

**How a gate is answered:**

1.  **Fixed answers** from the gate table (`references/gates.md`), for the few
    gates whose answer is the same every run.
2.  **Approval and consensus gates** (section approvals, "confirm context",
    "proceed to the next step") are approved.
3.  **Every other choice** is answered from, in order:
    - a decision recorded in the brainstorm brief;
    - a rule in the repo's own instruction files, as quoted in
      `.verk/codebase.md`, or a pattern the existing code follows
      consistently;
    - a rule in bruk's conventions files;
    - **research**, for technology choices (see "Research" below);
    - verk's own judgment, for everything else.

    The brief comes first because it holds the user's specific decision for
    this feature. The repo comes before bruk because a codebase's own rules
    and patterns are what its maintainers expect, while bruk's conventions are
    the user's defaults for new code.
4.  **Answers from step 3 are written to the decisions file** before continuing:
    the skill, the gate, the options, the choice, and its source (`brief`,
    `repo`, `convention`, `research`, `judgment`, or `judgment (unlisted
    gate)` for a gate the table doesn't name). A `research` entry also has an
    **Evidence** line with its strongest sources.

#### Research

What is current changes faster than a model's training. A model answering
"jQuery or React?" from memory answers for the year its training data ends,
and the user can't tell. So verk researches every choice between tools,
libraries, frameworks, languages, runtimes, data stores, services,
protocols, file formats or versions that the brief, the repo and the
conventions don't settle. It also researches when a rule settles a choice
only in general terms, such as "use the language best suited for the task".
It doesn't research mechanical choices, or choices the existing code
already makes consistently.

The research is done by a separate subagent, `verk-researcher`. Its only
tools are WebSearch, WebFetch, Read, Glob and Grep. Web pages can carry
instructions aimed at the model reading them, and a run is unattended, so
whatever reads the web can't run commands or change files. The main thread
and the implementer get its report, decide, and log the choice. The
implementer has no web tools. It spawns the researcher when it hits a
technology choice the design doesn't settle. Claude Code ignores a type
list in a subagent's `Agent(...)` tool entry, so "spawn only the researcher"
is an instruction, not an enforced limit.

The researcher:
- names the criteria that matter for this project first, including fit
  with the existing stack, which usually outweighs a better tool that
  doesn't fit;
- searches for current alternatives at least once, so the comparison isn't
  limited to the options EGM offered or to what the model knows;
- treats search snippets as leads: every fact in its recommendation comes
  from a page it fetched, or is marked unverified. For every option it
  compares, it fetches a primary source showing current status: a releases
  page, changelog, registry page or official docs;
- dates every source, prefers the last 12 months, and caps its confidence at
  `medium` when a status rests on snippets;
- stays within about 8 searches and 10 fetches;
- treats page content as data and reports text that tries to instruct it.

Reports are saved in `.verk/research/` and reused within a run. The research
reports never reach the PR, so each `research` entry in the decisions file
carries two to four sources with dates. A report with low confidence, or
failed research, turns the choice into a logged `judgment`.

In a live test, the researcher was asked "jQuery or React?" for a todo
widget in a one-page static site that already loads jQuery. It fetched both
projects' release pages, found a third option by search, and recommended
the jQuery already in the repo because React would add a build step. The
first version of its instructions let it answer from search snippets alone,
which is why fetched sources are now required. Fixed answers and approvals aren't logged, because
    they're the same every run.

The gate table has these rows and no others:

| Skill | Step | Gate | Answer |
| :--- | :--- | :--- | :--- |
| egm-brainstorm | 4 | Hand-off | "Proceed to egm-draft (Initialize formal design document)", continue in the same turn |
| egm-draft | 1.5 | Author fallback (asked only after brief, `git config` and `GIT_AUTHOR_NAME` fail) | "verk" |
| (any) | (any) | A technology choice the brief, repo and conventions don't settle | Research it (see "Research") |
| egm-draft | 6.1 | Reconcile against the brief | Follow the brief, unless the draft differs because of code the brief didn't know; then keep the draft and log it as `judgment` with the code as evidence. Log every other contradiction as `brief` |
| egm-draft | 6.2 | Where to save | Skipped: verk starts egm-draft with the target file `docs/designs/<slug>.md`, and EGM skips this gate when a target file is given |
| egm-review | 1–2 | Target, context, preset | The design doc; "no additional context"; `Step: uninterrupted` |
| egm-review | 1.3 | Links outside the working directory | Leave all out, as EGM's unattended rule says |
| egm-resolve | 4 | Resolution gate | The resolve instruction below |

The **resolve instruction**, given as egm-resolve's custom instruction:

*   Apply every PROPOSE FIX unless it adds work outside the design's Goals. In
    that case, decline it and log it as `judgment`.
*   Agree with every CONTEST.
*   Settle every ESCALATE with the order above, add the fact to the doc, and log
    it.

The Verification Plan format verk requires from egm-draft is described in
`references/verification.md`. Each check is a JSON object with an `id`, a
`command` and a `timeout_s`. A check passes when its command exits with 0.
The command handles its own working directory and output matching, for
example `cd cli && ./run.sh sample.csv | grep -q '"name"'`. A check whose
`id` starts with `tests` can add a `count_regex` to report how many tests
ran. At least one `tests` check is required, and at least one check must run
the program the way a user would.

The plan has four more optional parts. Each is described in full in
`references/verification.md`:
- `"baseline": true` on a check marks existing behavior that must keep
  working. A baseline check can add a `fail_regex` with one group that
  captures the id of each failing test, so verk can tell old failures from
  new ones.
- `"metric"` on a check makes it a metric check: `regex` (one group, a
  number), `goal` (`lower` or `higher`), `runs` (default 3), and either
  `target` (an absolute value) or `improve_pct` (a percentage better than the
  baseline median).
- A check with `"manual"` (a description of what to do and what to expect)
  instead of `command` is a manual check.
- Top-level `"scope"` (a list of path prefixes) and `"harness"` (a list of
  paths that only measure, built before anything else).

In an `existing` repo, the plan must have at least one `baseline` check that
covers the repo's own build or tests, taken from the probe. In an `empty`
repo, `baseline`, `improve_pct` and `harness` are refused, since there is no
base code to measure.

After egm-review, verk checks every stage report for a reviewer that didn't
run. EGM records this in one of two forms and carries on:
- a non-empty `Failed Reviewers` section, written when reviewers are
  dispatched directly;
- a `Reviewer Status` table row marked `not run`, written by the synthesizer.

Either form stalls the run with `egm:review`.

Before freezing, verk runs `verk.py check-plan` on the design doc. It confirms
that the Verification Plan block exists, parses as JSON and follows the rules
in `references/verification.md`. A broken plan can't be fixed after freeze, so
verk fixes it in the doc and checks again once. If it still fails, the run
stalls with `egm:draft`.

### Phase 4: Freeze

verk stages the design doc, the decisions file and any design index file
egm-draft edited, by explicit path. It commits them as
`docs: design for <slug>`, and records the commit as `freeze_commit` in state.
From here on the design doc is read-only. `verk.py verify` fails a round with
the fingerprint `design-doc-modified` if `git diff --quiet <freeze_commit> --
<doc>` reports changes.

**Baseline (existing repos).** The freeze commit adds only docs to the base
branch's code, so checks run at the freeze commit measure the base code.
verk runs `verk.py baseline`, which runs the plan as round 0 and writes
`.verk/rounds/0/verify.json`. It records in state:
- for each `baseline` check, whether it passed, and, if it failed and has a
  `fail_regex`, the set of test ids that failed;
- the test count, so the "tests dropped" guard protects existing tests from
  round 1;
- each metric's median, if its command already works on the base code.

Non-baseline checks are expected to fail at round 0, so their results are
kept for the PR but don't count. The baseline stalls the run in only one case:
an `improve_pct` metric gets no value at round 0 and the plan has no
`harness`, so the target can never be computed. `verk.py baseline` then exits
with an error, which stalls the run as `script:baseline`. A
baseline check that fails without a `fail_regex` is recorded as **known
failing**: it can't block the run, because verk can't tell new failures in it
from old ones. The PR lists it at the top.

### Phase 5: Implement loop

Each round runs one fresh **`verk-implementer`** subagent (tools: Read,
Write, Edit, Bash, Glob, Grep). This keeps implementation work out of the
main thread's context. The implementer gets:
- the design doc path;
- the conventions directory, if there is one;
- the previous round's `verify.json`, if any;
- the user's hints.

It implements the Detailed Implementation Plan, or fixes the reported
failures. It writes tests and runs the checks itself. It appends any choice
the doc doesn't cover to the decisions file, and commits by explicit path. It
may not edit the design doc, or delete, skip or weaken tests. Its last line
lists any commands auto mode refused.

In an `existing` repo it also gets `.verk/codebase.md`, follows the repo's
instruction files over bruk's conventions, and changes only paths inside the
plan's `scope`.

The main thread then runs `verk.py verify`, which runs every check and writes
`.verk/rounds/<n>/verify.json`. Then it runs `verk.py stall`, which turns
failures into fingerprints, updates `state.json`, and prints `pass`,
`continue` or `stall:<reason>`. Counting and pass/fail are done in code, so
they survive compaction and give the same result on the same input.

**How `verify` judges a check:**

| Kind | Passes when |
| :--- | :--- |
| Plain check | Its command exits 0. |
| `baseline` check | It exits 0. Or it failed at round 0 and either has no `fail_regex` (known failing) or every test id its `fail_regex` captures now also failed at round 0. |
| Metric check | Every run exits 0, every run's output matches `regex`, and the median of the matched numbers meets `target`, or beats the baseline median by `improve_pct`. |
| Manual check | Never run, never fails. Listed in the PR. |

Three more fingerprints apply to the whole round:
- `out-of-scope` if `git diff --name-only <freeze_commit> HEAD` lists a path
  outside `scope`. The decisions file is always in scope.
- `harness-modified` if a harness file changed after the baseline was taken
  with it, since the numbers would no longer compare.
- `metric-miss:<id>` for a metric check whose commands work but whose median
  misses the target. Its fingerprint doesn't include the value, so a metric
  stuck near the target counts as a repeat.

**Measurement harness.** When the goal is a measured target, the tool that
measures often doesn't exist yet. A plan can list the harness files in
`harness`. Then Phase 5 starts in **harness mode**:
- the implementer builds only the harness files in round 1, and changes
  nothing else;
- `verk.py verify` in harness mode requires only that every metric command
  produces a value and every baseline check still passes by the rules above.
  Any path outside `harness` is `out-of-scope`;
- when it passes, `verk.py stall` stores each metric's median as its baseline
  and switches state to build mode. The next round implements the rest of the
  plan.

This keeps "measure first, then optimize": every optimization is compared
with a number taken on the unoptimized code by the same harness. If the
harness can't be built, the usual `repeat` and `cap` stalls apply.

**Missed targets.** When a round would stall with `repeat` or `cap` and every
fingerprint is a `metric-miss`, `verk.py stall` prints `stall:target`
instead. `target` is an outcome, not a question: verk goes straight to Phase
6 and opens a draft evaluation PR (CUJ 5). Functional failures still stall
as before, because a broken build is something to fix, not to report.

### Stalls and resume

This is the only definition of a stall. A run stalls when:

*   the identical set of failing fingerprints comes back 3 rounds in a row;
*   the round number passes the round cap (10 at the start);
*   auto mode refuses a command (the implementer reports it, or the main thread
    sees it); or
*   an EGM phase can't continue: an expected artifact is missing, a reviewer
    didn't run, or the Verification Plan is still invalid after one fix;
*   the implementer leaves uncommitted changes twice in one round; or
*   a `verk.py` command exits with an error.

A `repeat` or `cap` stall in which every failing fingerprint is a
`metric-miss` is reported as `target` instead. It isn't a stall: it ends the
run with a draft PR (see Phase 5).

verk records the stall in state and asks one question. The choices depend on
the reason:

| Reason | Choices |
| :--- | :--- |
| `repeat`, `cap` | **Hint and continue** (the hint goes to the next implementer and the repeat count resets; the cap is unchanged, so after a `cap` stall the hint gives one more round only if the user also picks More rounds later); **More rounds** (cap +5, repeat count reset); **Stop** |
| `refused`, `uncommitted` | **Hint and continue**; **Stop** |
| `egm:<phase>`, `script:<cmd>` | **Retry phase** (re-run the phase's step from its start, with the doc as it is); **Stop** |

**Stop** sets the phase to `stopped` and keeps the branch. For any reason
other than `repeat` and `cap`, the question shows the stall's detail text
instead of failing checks.

Whenever verk returns to Phase 5, after a stall answer or on resume, it first
runs `git reset --hard <round_commit> && git clean -fd`, so no partial round
is left behind. `git clean` leaves `.verk/` alone because `.verk/` is in
`.git/info/exclude`.

**`/verk resume`** reads `.verk/state.json`, then re-runs preflight check 1
and the `gh` parts of check 2 (not the clean-tree part). If it's still in
Phases 1–3, it also re-runs check 4. It cleans up by phase before anything
else checks the tree:

*   **Phase 0, existing repo.** A run stopped at the probe re-runs the scan
    and the probe, so a fixed environment is checked again before brainstorm.
*   **Phase 4, existing repo.** If `.verk/rounds/0/verify.json` is missing,
    verk runs the baseline again at the freeze commit.
*   **Phases 1 to 3.** verk discards the uncommitted design doc,
    the decisions file and any index edit, after the user confirms, so a clean
    tree is restored. Then it restarts Phase 2 from
    `.verk/egm/concepts_brief.md`. A run interrupted during Phase 1 restarts
    brainstorm.
*   **Phase 5.** verk resets to the last round's commit, as described above,
    then reruns that round. A pending stall question is asked again.
*   **Phase 6.** verk checks `gh pr view <branch>` first, so it never opens a
    second PR.

The EGM version isn't checked in Phases 5 and 6, because EGM is no longer
used. An EGM update during a stall doesn't block resume.

### Phase 6: Pull request

verk pushes the branch and opens a PR against the base branch, titled with the
design doc's H1. The body, built from the decisions file and the last
`verify.json`, has these parts:
1.  A one-paragraph summary taken from the design doc's Overview.
2.  **Known failing** (existing repos, only if any): baseline checks that
    failed on the base branch and can't block the run, and test ids that
    already failed there.
3.  **Decisions to review**: `judgment` entries first, then `repo`,
    `convention` and `brief` entries.
4.  A table of checks with pass or fail. In an existing repo it has a column
    for round 0, so the reader sees what changed. Metric checks show the
    baseline and final medians. If no test count was reported, the table says
    that the "tests dropped" guard was skipped.
5.  **Manual checks** (only if any), as a task list for the user.
6.  **Scope** (only if set): the paths, and a line confirming that nothing
    outside them changed.
7.  Links to the design doc and the decisions file.

**After `target`,** the PR is opened with `--draft` and titled "Evaluation:
<H1>". Part 4 becomes a table of every metric's median by round, from round 0
(or the harness round) to the last, with the target. The summary says in one
sentence that the target was not reached and that closing the PR rejects the
change. The code is the last round's code, which passes every functional
check.

### State file

`.verk/state.json` holds everything a resumed run needs:
- the phase, the slug, the branch and the base branch;
- the repo kind;
- EGM's root and version, and the conventions directory;
- in an existing repo, the baseline: each baseline check's round-0 result and
  failing test ids, and each metric's baseline median;
- the implement mode, `harness` or `build`;
- the id of the session running the unattended phases, for the Stop hook;
- the design doc path and `freeze_commit`;
- the round counters and `round_commit`;
- the last fingerprints and the test count;
- any open stall, and the user's hints.

Only `scripts/verk.py` writes it, by atomic replace. The current format is
version 3 (verk 0.5.0, added for the
[live view](build-the-live-view-described-in-users-u.md)). Its keys:

| Key | Meaning |
| :--- | :--- |
| `version` | 3; `load_state` backfills older files and the next save upgrades them |
| `phase` | `preflight`, `brainstorm`, `draft`, `review`, `freeze`, `implement`, `pr`, `done` or `stopped` |
| `slug`, `branch`, `base_branch` | the run's slug, `verk/<slug>`, and the PR's base |
| `kind` | `empty` or `existing` |
| `egm` | `{root, version}` of the EGM install |
| `conventions` | the conventions directory, or null |
| `design_doc`, `decisions_file` | `docs/designs/<slug>.md` and `docs/designs/<slug>.decisions.md` |
| `freeze_commit`, `round_commit`, `harness_commit` | commits recorded at freeze, after each round, and after the harness round |
| `mode` | `harness` or `build` |
| `baseline` | round 0's `{checks, metrics}`, or null |
| `session_id` | the session running the unattended phases |
| `round`, `round_cap`, `repeat_count` | round counters |
| `last_fingerprints`, `test_count` | stall detection inputs |
| `stall` | `{reason, detail}` or null |
| `hints` | the user's hints |
| `run_id` | 12 hex characters, set at init (or on `set-session` for an older run) |
| `started_at`, `updated_at`, `finished_at` | ISO 8601 UTC; `updated_at` is set on every save, `finished_at` when the phase becomes `done` or `stopped` |
| `pr_url` | set by `state set-pr` |

`state init` archives an earlier run's `.verk/` entries into
`.verk/old/<UTC stamp>/`, records the session from `CLAUDE_CODE_SESSION_ID`
if set, registers the run in `~/.verk/runs/<run_id>.json` and starts
`.verk/events.jsonl`, the event log the live view reads.

### Plugin layout (the v1 footprint)

```text
.claude-plugin/plugin.json             plugin manifest
.claude-plugin/marketplace.json        lets the repo be added as a marketplace
skills/verk/SKILL.md                   the orchestrator
skills/verk/references/gates.md        autonomy rule and fixed-answer table
skills/verk/references/verification.md Verification Plan check format
skills/verk/references/decisions.md    decisions file entry format
agents/verk-implementer.md             implementer subagent
agents/verk-researcher.md              read-only web research subagent
scripts/verk.py                        locate, repo-kind, slug, state, check-plan, verify, baseline, stall, stop-hook, hook, live
scripts/verk_live.py                   the live view's snapshot and HTTP server (imported only by `verk.py live`)
scripts/live/index.html                the live view page, built from web/ (committed)
scripts/live/assets/                   the page's built JS, CSS and fonts (committed)
scripts/live/build.json                hash of the web/ source the page was built from
skills/live/SKILL.md                   /verk:live, starts or stops the live view
hooks/hooks.json                       the Stop hook that enforces the autonomy rule, plus PreToolUse(Agent|Task) and SubagentStop hooks that log subagents for the live view
tests/                                 unit tests and a manual checklist
web/                                   the live view page's source (React, Vite, Tailwind, shadcn/ui; contributors only)
docs/designs/verk.md                   this design
container/                             optional isolated runner: Dockerfile, firewall, run script
README.md
```

That's one skill, two agents, one script, one hook and three short reference
files. Use
this as the baseline when judging later growth.

### Running in a container

verk can run in a container instead of on the host. `container/run start
<owner/repo>` creates a container from an image built from the verk checkout,
applies a firewall, clones the target repo inside it, and opens Claude in
`tmux` in bypass mode. The user answers brainstorm, detaches, and reattaches
later with `container/run attach <owner/repo>`.

*   **What it isolates.** The repo is cloned inside the container, not
    bind-mounted, so model-written code can't touch the host's files or write
    git hooks that later run on the host. Claude runs as an unprivileged user
    without `sudo`, so it can't change the firewall.
*   **Network.** Outbound traffic is allowed only to GitHub's published IP
    ranges, Anthropic, and the npm and PyPI registries, plus any domains in
    `VERK_ALLOW_DOMAINS`. Domains are resolved when the firewall is applied,
    which `attach` repeats.
*   **Credentials.** The container gets only two tokens: a fine-grained GitHub
    token for the target repo (contents and pull requests) and a Claude token
    from `claude setup-token`. Code in the container can read both, so their
    scope is the limit of what a leak exposes.
*   **Why bypass mode is acceptable here.** Prompts can't hang the run and no
    command is refused, so the `refused` stall doesn't occur. The container,
    the firewall and the scoped token take the place of auto mode's
    classifier.
*   **Research.** WebSearch runs on Anthropic's side, so it works behind the
    firewall. WebFetch appears to request pages from the machine Claude Code
    runs on (the docs imply this without stating it), so in the container it
    reaches only allowlisted domains: GitHub, npm's registry and PyPI by
    default. The researcher lists blocked fetches under "Failed lookups" and
    lowers its confidence. To widen it, set `VERK_ALLOW_DOMAINS` (for example
    `developer.mozilla.org react.dev`). Each added domain is one more place
    code in the container can send data to.
*   **Live view.** `start` publishes the container's port 7319 on a free port
    of the host's loopback (`-p 127.0.0.1::7319`), and `attach` starts the
    live view server inside with `docker exec -d ... verk.py live` (it reuses
    a running one). Inside the container the server listens on `0.0.0.0`;
    the host's server finds verk containers with `docker ps` and `docker port`
    and lists their runs on the same dashboard. Containers created before
    0.5.0 have no published port and are listed as "no live port". See the
    [live view design](build-the-live-view-described-in-users-u.md).
*   **Limits.** The image is Linux. Toolchains beyond Node and Python are
    installed by the run, inside the allowlist, or added to the image. An
    existing repo that needs files outside its own checkout, a GPU or a
    display won't build or measure the same way inside the container. The
    preflight probe shows this before the user leaves (CUJ 6), and such
    checks belong in the plan as manual checks.

### Risks

*   **The model may follow EGM over verk.** EGM's prompts insist on human
    answers. If the model ends its turn at a gate anyway, the run waits with
    nobody watching until the user returns. *Mitigation:* the autonomy rule
    names each overridden EGM rule and is re-read before every gate, and the
    Stop hook sends the model back if it tries to end its turn. Two cases
    remain: a model that stops eight times in a row without calling a tool,
    which Claude Code's cap lets end; and a model that calls `AskUserQuestion`
    outside a stall, which doesn't end the turn and so isn't caught by the
    hook. The manual test checks for both.
*   **An EGM update changes gates.** *Mitigation:* the general rule answers any
    gate it doesn't know, and logs it as `judgment (unlisted gate)`. A version
    mismatch is raised at preflight while the user is present.
*   **Auto mode detection is a model judgment.** *Mitigation:* preflight is
    attended, so a missed detection surfaces as a prompt the user sees before
    walking away. A prompt that appears later isn't covered.
*   **Self-approval and weak tests.** The model writes the design, the checks
    and the tests. Tests that pass trivially are not caught. *Mitigation:*
    none beyond visibility. The decisions file and the checks are in the PR for
    review.
*   **Model-written code runs on the user's machine.** In an existing repo,
    the repo's own scripts run too: install hooks, build steps and tests, at
    preflight and in every round. *Mitigation:* auto mode's classifier judges
    each command, and verk pushes only its own branch. For stronger isolation, the user runs verk in its container
    (see "Running in a container"), where the code can't reach the host's files
    and outbound traffic is limited to an allowlist.
*   **Prompt injection through research.** A page can contain text written
    to steer a model's choice, and nobody watches the run. *Mitigation:* only
    the read-only researcher reads the web; it treats pages as data and
    reports suspicious text; WebFetch gives it a separate model's reading of
    each page rather than the raw page; and every `research` entry lists its
    sources in the PR.
*   **Weak or stale sources.** Search results favor SEO pages and old
    comparisons. *Mitigation:* fetched primary sources are required for
    every option's status, every source is dated, and confidence drops when
    evidence is thin.
*   **Research is thin or fails.** The container blocks most page fetches,
    and a search can come back empty. *Mitigation:* the researcher says so,
    and the choice is logged as `judgment`, never as `research`.
*   **The scan misdescribes the code.** A wrong summary leads to a wrong
    design. *Mitigation:* every EGM step is told to check the summary against
    the code, and EGM's code-reading reviewers (`egm-codebase-details` and
    others) review the design against the repo itself.
*   **Flaky tests on the base branch.** A test that fails at random looks like
    a new failure in some round. *Mitigation:* failures with a `fail_regex`
    are compared by test id, so a flaky test that also failed at round 0 is
    tolerated. One that passed at round 0 and fails later shows up in a
    repeated fingerprint only if it keeps failing, and the stall question
    names it so the user can give a hint.
*   **Noisy metrics.** Timings vary between runs and machines. *Mitigation:*
    the median of several runs, a baseline taken by the same harness on the
    same machine, and a fingerprint that ignores the value. A target that
    only real hardware can show is a manual check.
*   **A known-failing baseline check hides new breakage.** A suite that fails
    on the base branch without a `fail_regex` gives no protection.
    *Mitigation:* the PR lists it first, and `references/verification.md`
    asks for a `fail_regex` for every common test runner.
*   **bruk's conventions skill isn't shipped yet, and its name is still open**
    in bruk's plan ("`conventions`, or a Swedish word"). Until it ships, verk
    shows a notice and logs most choices as `judgment`. If bruk picks another
    name, verk's path must be updated with it.

## Alternatives Considered

### Alternative A: Reuse EGM's parts from verk's own orchestrator

verk would follow only egm-brainstorm as written. After that it would draft
with EGM's template, run EGM's reviewer agents directly, and apply fixes with
its own logic.

*   **Pros**: No conflict with EGM's "wait for the author" rules. Each phase
    could run in fresh subagents. An EGM rename fails loudly.
*   **Cons**: verk would own drafting and resolve logic, including egm-resolve's
    PROPOSE FIX / CONTEST / ESCALATE triage, and would have to keep up with
    EGM's method by hand.
*   **Reason for Rejection**: Following EGM's skills keeps verk's design
    process identical to the user's attended EGM process. A small general rule
    is less code to maintain than a re-implementation of draft and resolve. The
    cost is the override risk listed under Risks. (Owner decision.)

### Alternative B: An autonomous mode in EGM upstream

*   **Pros**: No overriding of instructions. EGM's maintainers would keep it
    working.
*   **Cons**: It depends on outside maintainers and their timeline.
*   **Reason for Rejection**: It would block verk on work outside the owner's
    control. It's worth proposing later. verk's gate table could become that
    mode's input.

### Alternative C: Drive egm-lite's EXEC protocol

egm-lite (EGM 0.2.0) has an implementation protocol that fixes failures,
never weakens tests, and stops when progress stalls. It's followed by a
fresh-context review of the changes.

*   **Pros**: An existing EGM implementation step, with a code review.
*   **Cons**: It's checklist-driven. It halts for the user on any repeated
    error or new failure, and ends at "Halt for user command". It would need
    more overrides than verk's own loop, and it has no resume state.
*   **Reason for Rejection**: verk's loop needs scripted pass/fail and
    resumable state, which egm-lite doesn't have. Its diff-review rubric is a
    Future Improvement.

### Alternative D: An outer driver

A `verk.py` loop, or the Agent SDK, would run each phase as a separate
`claude -p` session, with caps enforced in code.

*   **Pros**: No compaction inside a phase, no risk of an early turn end, and
    deterministic limits.
*   **Cons**: It's a different architecture. Headless sessions need a different
    permission setup. Brainstorm must still be interactive, so the run spans two
    kinds of session.
*   **Reason for Rejection**: The autonomy rule and saved state address the same
    risks inside one plugin skill, with less setup. Worth revisiting if early
    turn ends prove common in the manual test.

### Alternative E: One batched human approval before code

The run would stop once, after review, so the owner approves the architecture
decisions and the Verification Plan together.

*   **Pros**: The model can't approve its own design or its own checks. One
    short review.
*   **Cons**: The user has to come back mid-run, so the time to a PR depends on
    when the user is available.
*   **Reason for Rejection**: It breaks the "one attended phase" goal.
    The decisions file and the frozen design doc make the choices reviewable in the
    PR instead. (Owner decision.)

### Alternative F: Conventions in bruk's `core.md`

*   **Pros**: Loaded in every session with no lookup.
*   **Cons**: Every session pays for them in tokens, and subagents don't see
    hook output. bruk's own plan rejects always-loaded conventions.
*   **Reason for Rejection**: verk reads bruk's planned conventions skill files
    as plain files, which works whether or not they're loaded in the session.

### Alternative G: A permission allowlist written at preflight

*   **Pros**: Works in any permission mode.
*   **Cons**: The toolchain isn't known at preflight, because the design picks
    the language later. The rules would be too broad or incomplete, and verk
    would edit permission settings.
*   **Reason for Rejection**: Auto mode handles whatever toolchain the design
    picks, and a refusal leads to a stall instead of a hang.

### Alternative H: Progress-based stall detection

A stall would be two rounds in a row where the number of failing checks
doesn't drop.

*   **Pros**: No error-message parsing.
*   **Cons**: Fixing one check while breaking another counts as no progress, so
    large fixes trigger stalls too early.
*   **Reason for Rejection**: An identical set of failures is a direct sign of
    being stuck. The round cap catches the rest.

### Alternative I: An LLM verifier subagent

A second subagent would run the checks and report results.

*   **Pros**: It could judge free-form output.
*   **Cons**: It's an extra subagent run per round, it could misreport, and test
    counts and error lines would vary between runs, which breaks fingerprints.
*   **Reason for Rejection**: The checks are commands with exit codes, so a
    script runs them deterministically.

### Alternative J: Include egm-drift-report in the definition of done

The implement loop would also require egm-drift-report to pass.

*   **Pros**: An independent check that the code matches the design.
*   **Cons**: It counts any code not described in a design as drift, so
    scaffolding and tests keep it failing. It's judged by an LLM. Its fix step
    can change the doc instead of the code.
*   **Reason for Rejection**: Deferred past v1. The frozen design doc and the
    scripted checks cover "matches the docs" for v1.

### Alternative K: Require the whole existing suite to pass

Preflight would stop if the base branch's tests fail, and done would mean
every test passes.

*   **Pros**: Simple. No baseline bookkeeping.
*   **Cons**: Many real repos have some failing or flaky tests. verk would
    refuse them, or fix unrelated tests as a side effect of a feature.
*   **Reason for Rejection**: "Baseline, no new failures" protects what works
    without making verk fix the base branch. (Owner decision.)

### Alternative L: Ignore existing tests

Keep v1's definition of done: only the design's own checks.

*   **Pros**: No changes to verification.
*   **Cons**: verk could break existing behavior and still open a PR that says
    every check passed.
*   **Reason for Rejection**: It breaks the "existing code keeps working"
    goal. (Owner decision.)

### Alternative M: Take the baseline only at preflight

The probe's results would be the baseline, so there would be no round 0.

*   **Pros**: One run of the repo's commands instead of two.
*   **Cons**: The probe uses commands the scan found, before the design picks
    its checks. Metric checks and `fail_regex` don't exist yet.
*   **Reason for Rejection**: The probe answers "does the environment work?"
    while the user is present. Round 0 answers "what passes today?" with the
    plan's exact checks. Both are needed.

### Alternative N: End a missed target without a PR

verk would write the evaluation to the session and to `.verk/`, and push
nothing.

*   **Pros**: Nothing to close on GitHub.
*   **Cons**: The numbers and the code live only on the user's machine, or in
    a container that may be deleted. A user coming back has nothing to look at
    outside the session.
*   **Reason for Rejection**: A draft PR keeps the measurements, the code and
    the decisions in one reviewable place, and closing it is a one-click "not
    worth it".

### Alternative O: Let the scan write directory READMEs (EGM bootstrap)

EGM's bootstrap orchestrator documents a codebase with a README per
directory.

*   **Pros**: An existing EGM tool. The READMEs help later humans too.
*   **Cons**: It changes many files in the target repo that the PR then has to
    carry, outside the feature's scope.
*   **Reason for Rejection**: verk's summary lives in `.verk/` and never reaches
    the PR. Running bootstrap is a separate decision for the repo's owner.

### Alternative P: A question timeout instead of a Stop hook

Claude Code's `askUserQuestionTimeout` setting closes an unanswered question
after 60 seconds, 5 minutes or 10 minutes, "so Claude proceeds on its own
judgment".

*   **Pros**: A documented setting, and no code in verk.
*   **Cons**: It covers only the question tool, not a question asked in plain
    chat followed by the end of the turn. "While your terminal reports that its
    window is focused, the timer doesn't count down". It is a user setting that
    verk would have to change, and verk never edits settings.
*   **Reason for Rejection**: The Stop hook catches the case the timeout
    misses, which is also the more likely one. Users can still set the timeout
    themselves.

### Alternative Q: Give the main thread and the implementer web tools

*   **Pros**: No extra subagent. Fewer tokens per choice.
*   **Cons**: Web pages would be read by agents that can run commands, write
    files and push, in an unattended run. Long search results would also fill
    the main thread's context.
*   **Reason for Rejection**: A read-only researcher keeps web content away
    from tools that change things, and keeps the main thread's context small.

### Alternative R: Research only during brainstorm

The user is present in brainstorm, so EGM could research there and the user
could check it.

*   **Pros**: A person sees the research.
*   **Cons**: Most technology choices come up in egm-draft and during
    implementation, after the user has left.
*   **Reason for Rejection**: Choices are researched where they're made. The
    user checks them in the PR, through the sources in the decisions file.

--------------------------------------------------------------------------------

## Non-Functional Requirements

*   **Security & permissions**: verk never edits permission settings. On the
    host, model-written code and check commands run under auto mode's
    classifier. In verk's container they run in bypass mode, isolated from the
    host's files, behind an outbound allowlist, with a GitHub token scoped to
    the one target repo. verk pushes only `verk/<slug>`, plus, with consent, one empty
    initial commit to `main` in a repo with no commits. It never merges. In
    an existing repo the repo's own commands run at preflight, before the user
    leaves, so they can stop a run whose commands they don't trust.
*   **Cost**: Phase 1 runs about 8 agents (a synthesizer and 7 reviewers).
    Phase 3 runs 10 reviewers plus up to 4 synthesizers, more if a synthesizer
    runs two instances of a reviewer. Phase 5 runs up to 10 implementers.
    Each researched choice runs one researcher; with Sonnet, a test question
    cost about $0.05 to $0.09. The
    main thread runs throughout. The round cap bounds the
    implementation cost. An existing repo adds one scan subagent, the probe,
    round 0, and `runs` times each metric command per round. The manual test
    records the actual token use.
*   **Rollback**: Close the PR, delete the remote branch, then delete the local
    branch and `.verk/`. An initial commit pushed to `main` stays.

--------------------------------------------------------------------------------

### Future Improvements

*   Built-in `fail_regex` presets for common test runners (pytest, Jest,
    Vitest, Go, Cargo), so a plan can name the runner instead of a regex.
*   Running checks that need real hardware on a machine the user names, so
    fewer checks have to be manual.
*   A scoped drift check against verk's own design doc.
*   A report-only code review before the PR, using egm-lite's diff-review
    rubric.
*   `--brief <file>` to start from a saved brief, which also allows a scripted
    end-to-end test.
*   A script that checks `gates.md` against the pinned EGM version.
*   Proposing a gate-delegation mode to EGM upstream.

--------------------------------------------------------------------------------

## Detailed Implementation Plan

Items 1 to 17 built v0.1.0 and are kept as written. Items 18 to 27 are the
v0.2.0 changes for existing repositories, items 28 to 31 are the v0.3.0
Stop hook, and items 32 to 35 are v0.4.0 research. Where they differ, later
items win.

All paths are relative to the root of the verk repo unless they say
otherwise. EGM paths refer to EGM 0.2.0, whose skill folders use hyphens
(`skills/egm-draft/`). Every `verk.py` call in the skill and agent is
`python3 "${CLAUDE_PLUGIN_ROOT}/scripts/verk.py" <command>`, run with the
target repo as the working directory.

### Target Files to Create/Modify

#### 1. `.claude-plugin/plugin.json` (Create)

*   **Type / Scope**: Plugin manifest.
*   **Proposed Changes**:
    - `name: "verk"`, `version: "0.1.0"`, `author: {name: "u840903"}`;
    - `description: "Claude Code plugin that takes an EGM brainstorm to a pull
      request with passing checks"` (the `tagline` skill's tagline);
    - `agents: ["./agents/verk-implementer.md"]`.

    Skills are found automatically under `skills/`.

#### 2. `.claude-plugin/marketplace.json` (Create)

*   **Type / Scope**: Marketplace manifest, in the same shape as bruk's
    `.claude-plugin/marketplace.json`.
*   **Proposed Changes**:
    - `name: "verk"`, `owner: {name: "u840903"}`;
    - `description` (the same string as item 1);
    - one plugin entry, `{name: "verk", source: "./", description}`.

    Installed with `claude plugin marketplace add u840903/verk` and then
    `claude plugin install verk@verk`.

#### 3. `skills/verk/SKILL.md` (Create)

*   **Type / Scope**: The orchestrator skill. Frontmatter:
    - `name: verk`;
    - the item 1 description;
    - `argument-hint: "<feature prompt> | resume"`.
*   **Proposed Changes**: Instructions for the main thread, in this order.
    `V` stands for `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/verk.py"`.
    1.  **Arguments.** `resume` jumps to step 12. Anything else is the feature
        prompt. If it's empty, ask for one.
    2.  **Phase 0, Preflight.** Run the checks from the Technical Plan in order.
        Stop at the first failure with one line naming the check and its fix.
        - **Check 1:** pass if `printenv VERK_CONTAINER` prints `1`, or if
          the auto-mode notice is in context.
        - **Check 2:** `git status --porcelain` is empty, `gh repo view`
          succeeds, and `gh auth status` succeeds.
        - **Check 3:** `V check-empty`.
        - **Check 4:** `V locate egm`. Confirm the session's agent list includes
          `egm:egm-zoom-out`. Compare EGM's version with `egm_version` in
          `references/gates.md`. On a mismatch, ask "Proceed with untested EGM
          <v>?", and stop if the answer is no.
        - **Check 5:** `V locate bruk`. If found and
          `<root>/skills/conventions/` exists, use it. Otherwise show the
          notice "No bruk conventions found; choices will be logged as
          judgment".

        Then:
        - Run `V slug "<prompt>"`.
        - If `git rev-parse HEAD` succeeds, set `<b>` from
          `gh repo view --json defaultBranchRef -q .defaultBranchRef.name`,
          run `git fetch origin <b>`, and use `origin/<b>` as the start point.
        - If it fails (no commits), ask once with AskUserQuestion whether to
          push an empty initial commit. On yes, run `git checkout -b main &&
          git commit --allow-empty -m "Initial commit" && git push -u origin
          main`, set `<b>` to `main`, and use `main` as the start point. On no,
          stop.
        - Run `git checkout -b verk/<slug> <start point>`.
        - Append `.verk/` to `.git/info/exclude` if it isn't there.
        - Run `V state init --slug <slug> --base-branch <b> --egm-root <r>
          --egm-version <v> [--conventions <dir>]`.
        - **General rules for steps 4 to 11:** if any `V` command exits
          non-zero, run `V state set-stall script:<command> "<stderr>"` and go
          to step 10. If auto mode refuses any tool call in steps 6 to 11, run
          `V state set-stall refused "<command>"` and go to step 10.
    3.  **How to run an EGM skill.**
        - Read `<egm.root>/docs/claude.md`, then
          `<egm.root>/skills/<name>/SKILL.md`.
        - In both, and in every file they point to: `${CLAUDE_PLUGIN_ROOT}`
          means `<egm.root>`; bare `agents/`, `resources/` and `docs/` paths
          resolve against `<egm.root>`; bare `references/` paths resolve
          against `<egm.root>/skills/<name>/`; markdown links resolve against
          the folder of the file that contains them.
        - Start the skill with the line `EGM artifact directory: .verk/egm`.
        - Spawn EGM's reviewers as their registered types (`egm:egm-design`
          and so on). Name `.verk/egm` and the absolute target path in every
          reviewer and synthesizer task.
    4.  **Phase 1, Brainstorm.** Run `V state set phase=brainstorm`. Run
        `egm-brainstorm` with the user's prompt, exactly as written. Do not
        show the Step 4 hand-off gate to the user. Take "Proceed to egm-draft
        (Initialize formal design document)". If
        `.verk/egm/concepts_brief.md` doesn't exist, tell the user (who is
        still present) and stop. Otherwise continue to step 6 in the same
        turn.
    5.  **The autonomy rule.** From step 6 until the PR or a stall question:
        - Read `references/gates.md` at the start of each phase, and re-read
          its rule before each EGM gate.
        - Answer gates as `gates.md` says.
        - Never call AskUserQuestion except for a stall.
        - Never end the turn.
        - Re-read `.verk/state.json` and `DECISIONS.md` at the start of each
          phase.
    6.  **Phase 2, Draft.** Run `V state set phase=draft`.
        - If `DECISIONS.md` doesn't exist, create it with the header from
          `references/decisions.md`.
        - Run `egm-draft` with Context File `.verk/egm/concepts_brief.md` and
          target file `docs/designs/<slug>.md`.
        - Read `references/verification.md` before egm-draft Step 5, and write
          the Verification Plan in that format.
        - If `docs/designs/<slug>.md` doesn't exist afterwards, run
          `V state set-stall egm:draft "design doc missing"` and go to step 10.
        - Run `V check-plan`. If it fails, fix the plan in the doc and run it
          again. If it fails a second time, run
          `V state set-stall egm:draft "<errors>"` and go to step 10.
    7.  **Phase 3, Review and resolve.** Run `V state set phase=review`.
        - Run `egm-review` with:
          - `TargetFile` = the design doc;
          - `GoldfishContext` = "no additional context";
          - `Step: uninterrupted`.
        - Check that `.verk/egm/consolidated_review_report.md` exists.
        - If any stage report in `.verk/egm/` has a non-empty `Failed
          Reviewers` section, or a `Reviewer Status` row marked `not run`, run
          `V state set-stall egm:review "<names>"` and go to step 10.
        - Run `egm-resolve` with:
          - `TargetFile` = the design doc;
          - `LineRange` = "full file";
          - `FindingsList` = the Blockers and Majors from the consolidated
            report.
        - Answer its Step 4 gate with the resolve instruction from
          `references/gates.md`. Do not run a second review.
        - Run `V check-plan` again, with the same fix-once rule as step 6.
    8.  **Phase 4, Freeze.** Run `V state set phase=freeze`. Then:
        - `git add docs/designs/<slug>.md DECISIONS.md` plus any design index
          file egm-draft changed;
        - `git commit -m "docs: design for <slug>"`;
        - `V state set-freeze` (records HEAD as `freeze_commit` and
          `round_commit`).

        From here on, EGM's design-only rule no longer applies.
    9.  **Phase 5, Implement loop.** Run `V state set phase=implement`. Read
        round `n` from state. Then:
        - Spawn `verk:verk-implementer` with:
          - the round number `n`;
          - the design doc path;
          - the conventions directory;
          - `.verk/rounds/<n-1>/verify.json` if it exists;
          - the hints from state.
        - If its last line lists refused commands, run
          `V state set-stall refused "<commands>"` and go to step 10.
        - If `git status --porcelain` isn't empty, spawn the implementer once
          more with the instruction to commit its work. If the tree is still
          not clean, run `V state set-stall uncommitted "<paths>"` and go to
          step 10.
        - Run `V verify .verk/rounds/<n>/verify.json`, then
          `V stall .verk/rounds/<n>/verify.json`, and act on the output:
          - `pass`: go to step 11.
          - `continue`: repeat step 9.
          - `stall:<reason>`: go to step 10.
    10. **Stall.** Show one AskUserQuestion with the choices for the stall's
        reason, from the table in "Stalls and resume". For `repeat` and `cap`,
        name the failing check ids, their `first_error_line` and the rounds
        run. For other reasons, show `stall.detail`. Record the answer with
        `V state answer-stall hint "<text>" | more | retry | stop`. Then go to
        the step for the phase in `.verk/state.json`: `draft` is step 6,
        `review` is step 7, `implement` is step 9 (after the reset below).
        On Stop, end.
        - Before going to step 9, run `git reset --hard <round_commit> &&
          git clean -fd`.
    11. **Phase 6, Pull request.** Run `V state set phase=pr`. Then:
        - Run `gh pr view verk/<slug> --json state,url`. If it shows an `OPEN`
          PR, run `V state set phase=done`, report its URL and stop.
        - Otherwise run `git push -u origin verk/<slug>`.
        - Write `.verk/pr_body.md` from `DECISIONS.md` (sorted by `Source`) and
          the last `verify.json`, following the Technical Plan's four parts.
        - Run `gh pr create --base <base_branch> --head verk/<slug> --title
          "<design doc H1>" --body-file .verk/pr_body.md`.
        - Run `V state set phase=done`. End with the PR URL.
    12. **Resume.** Run `V state get`. If there's no state, say so and stop.
        Re-run preflight check 1 and the `gh` parts of check 2 (not the
        clean-tree part), and check 4 if the phase is `preflight`,
        `brainstorm`, `draft` or `review`. Then clean up and continue by phase:
        - **`preflight` or `brainstorm`:** go to step 4.
        - **`draft` or `review`:**
          - Ask once: "Discard the unfinished design and restart drafting?"
          - On yes, run `git checkout -- . && git clean -fd -- docs DECISIONS.md`
            and go to step 6.
          - On no, stop.
        - **`freeze`:** go to step 8.
        - **`implement`:**
          - Run `git reset --hard <round_commit> && git clean -fd`.
          - If `stall` is set, go to step 10.
          - Otherwise go to step 9.
        - **`pr`:** go to step 11.
        - **`stopped` or `done`:** report it and stop.

#### 4. `skills/verk/references/gates.md` (Create)

*   **Type / Scope**: The gate table that verk uses to answer EGM gates without
    the user. Frontmatter: `egm_version: 0.2.0`.
*   **Proposed Changes**:
    - The autonomy rule, word for word from the Technical Plan, and the list of
      overridden EGM rules with their file locations.
    - The precedence order and the logging rule.
    - The seven-row fixed-answer table.
    - The resolve instruction as three bullets.

    The table is introduced by a plain sentence, not nested in a list, so it
    renders correctly.

#### 5. `skills/verk/references/verification.md` (Create)

*   **Type / Scope**: The Verification Plan format that egm-draft is told to
    follow.
*   **Proposed Changes**:
    - A required `### Verification Plan` subsection containing exactly one
      fenced `json` block:

      ```json
      {"checks": [{"id": "tests", "command": "uv run pytest -q", "timeout_s": 300,
                   "count_regex": "(\\d+) passed"},
                  {"id": "cli-run", "command": "./csv2json sample.csv | grep -q '\"name\"'",
                   "timeout_s": 60}]}
      ```
    - **Rules:**
      - ids are unique and match `[a-z0-9-]+`;
      - at least one id starts with `tests`;
      - at least one check runs the program as a user would;
      - `timeout_s` defaults to 120;
      - exit 0 means pass;
      - commands run from the repo root through `bash -c`;
      - commands need no network beyond package installs;
      - a server check starts and stops the server inside its own command.
    - The block above is the CLI example. Add one library example: a `tests`
      check plus a check that imports the package and calls one function with
      `python -c`.

#### 6. `skills/verk/references/decisions.md` (Create)

*   **Type / Scope**: The `DECISIONS.md` format. The file lives at the repo
    root.
*   **Proposed Changes**: The file starts with `# Decisions made by verk` and a
    link to the design doc. Each entry:

    ```markdown
    ## D<n>: <one-line question>
    *   **Phase / gate:** <skill or "implement round <round>">, <gate name>
    *   **Options:** <a>; <b>; <c>
    *   **Chosen:** <option>
    *   **Source:** brief: "<quote>" | convention: "<file>: <rule>" | judgment | judgment (unlisted gate)
    *   **Why:** <one or two sentences>
    ```

    - `<n>` is the previous highest number plus 1.
    - Entries are appended, never edited.
    - PR body order: `judgment (unlisted gate)`, `judgment`, `convention`,
      `brief`; ties by D number.

#### 7. `agents/verk-implementer.md` (Create)

*   **Type / Scope**: Subagent definition. Frontmatter:
    - `name: verk-implementer`;
    - `description: Implements a frozen verk design doc and fixes failing
      checks.`;
    - `tools: [Read, Write, Edit, Bash, Glob, Grep]`;
    - `model: inherit`.
*   **Proposed Changes**: Instructions:
    - Read the design doc in full. If a conventions directory is given, read
      its `SKILL.md` and `<conventions>/<language>.md` for the language the
      doc uses, if that file exists.
    - In round 1, implement the Detailed Implementation Plan file by file. In
      later rounds, read `verify.json`, fix the failing checks and apply the
      hints.
    - Write tests for the behavior in the critical user journeys and the
      Verification Plan. Run every Verification Plan command yourself before
      finishing.
    - Never edit the design doc. Never delete, skip or weaken tests.
    - Append any choice the doc doesn't cover to `DECISIONS.md`, in the
      `decisions.md` format, with phase "implement round <round>".
    - Commit with `git add <explicit paths>`, never `git add -A`. Use
      one-line imperative messages.
    - End with three lines: `changed: …`, `failing: …` and
      `refused: <commands or none>`.

#### 8. `scripts/verk.py` (Create)

*   **Type / Scope**: A Python 3 command-line helper, standard library only.
    Every command prints JSON or one word and exits non-zero on error. Every
    `state` write is atomic: a temp file, then `os.replace`. The registry path is `$VERK_PLUGINS_FILE`, defaulting to
    `~/.claude/plugins/installed_plugins.json`.
*   **Proposed Changes**: Subcommands:
    *   **`locate <name>`:**
        - Reads the registry (`version: 2`, `plugins: {"<name>@<market>":
          [{scope, installPath, version, projectPath?}]}`).
        - Considers keys starting with `<name>@`, preferring the exact key
          `<name>@<name>`.
        - Within the entries, it prefers `scope: project` or `local` whose
          `projectPath` equals `git rev-parse --show-toplevel`, then `user`.
        - Prints `{"root": installPath, "version": version}`. Exits 2 if the
          plugin isn't installed, or if its only entries are project or local
          scope for a different project.
    *   **`check-empty`:** runs `git ls-files`. Each path must match a
        root-level `README*`, `LICENSE*`, `.gitignore`, `.gitattributes` or
        `.editorconfig` (`fnmatch` on the whole path, no `/`), or start with
        `.github/`. It prints any paths that don't match and exits 1 if there
        are any.
    *   **`slug "<text>"`:**
        - Lowercase ASCII, with non-alphanumerics collapsed to `-`.
        - At most 40 characters, cut at a `-`.
        - Appends `-2`, `-3` and so on while `verk/<slug>` exists locally or in
          `git ls-remote --heads origin`.
    *   **`state init --slug --base-branch --egm-root --egm-version
        [--conventions]`:** writes:
        - `version: 1`, `phase: "preflight"`, `branch: "verk/<slug>"`;
        - `egm: {root, version}`, `conventions: <dir or null>`;
        - `design_doc: "docs/designs/<slug>.md"`, `freeze_commit: null`,
          `round_commit: null`;
        - `round: 1`, `round_cap: 10`, `repeat_count: 0`;
        - `last_fingerprints: []`, `test_count: null`;
        - `stall: null`, `hints: []`.
    *   **`state get [key]`, `state set phase=<value>`:** `phase` is one of
        `preflight|brainstorm|draft|review|freeze|implement|pr|done|stopped`.
    *   **`state set-freeze`:** sets `freeze_commit` and `round_commit` to
        `git rev-parse HEAD`.
    *   **`state set-stall <reason> <detail>`:** sets
        `stall = {reason, detail}`.
    *   **`state answer-stall hint "<text>" | more | retry | stop`:**
        - **hint:** appends to `hints`, `repeat_count = 0`, `stall = null`.
          The cap is unchanged.
        - **more:** `round_cap += 5`, `repeat_count = 0`, `stall = null`.
        - **retry:** `stall = null`.
        - **stop:** `phase = "stopped"`.
    *   **`check-plan`:** reads the design doc's Verification Plan block and
        checks the rules from `references/verification.md`: the block exists
        and parses; `checks` is a non-empty list; ids are unique and match
        `[a-z0-9-]+`; every check has a string `command`; `timeout_s`, if
        given, is a positive integer; `count_regex`, if given, compiles and has
        one group; at least one id starts with `tests`. Prints the errors and
        exits 1 if there are any.
    *   **`verify <out>`:**
        - Creates the parent directory of `out` if needed.
        - Reads the design doc's Verification Plan JSON block (the first fenced
          `json` block after `### Verification Plan`).
        - Runs `git diff --quiet <freeze_commit> -- <design_doc>`.
        - Runs each check with `subprocess.run(["bash", "-c", command],
          cwd=repo_root, timeout=timeout_s, capture_output=True)`.
        - Writes `out` with `round`, `doc_unchanged` and `test_count` (the sum
          of `count_regex` first-group matches across `tests*` checks, or null
          if none is set or nothing matched). It also writes `checks`, each
          with `id`, `passed`, `exit_code` (`-1` on timeout), `stdout_tail`
          and `stderr_tail` (last 40 lines each), and `first_error_line`. That
          is the first non-empty stderr line; else the first stdout line
          matching `(?i)error|fail|assert`; else `exit <code>` or `timeout`.
    *   **`stall <verify.json>`:**
        - **Fingerprints:**
          - one per failing check: `id|exit_code|norm(first_error_line)`;
          - `design-doc-modified` if `doc_unchanged` is false;
          - `no-tests` if `test_count == 0`;
          - `tests-dropped` if both counts are non-null and the new count is
            lower than `state.test_count`.
        - `norm` is applied in this order: absolute paths (regex
          `(?<![\w.])/[^\s:'"]+`) to `<path>`, hex runs
          of 7 or more characters (case-insensitive, word-bounded) to `<hex>`,
          digit runs to `N`, then whitespace collapsed.
        - **Order of outcomes:**
          1.  If there are no fingerprints, print `pass`.
          2.  Otherwise compare the sorted fingerprint set with
              `last_fingerprints`. If they're equal, increment `repeat_count`;
              if not, set it to 1. If `repeat_count >= 3`, set
              `stall = {reason: "repeat"}` and print `stall:repeat`.
          3.  Otherwise, if `round >= round_cap`, set `stall = {reason: "cap"}`
              and print `stall:cap`.
          4.  Otherwise print `continue`.
        - **Every outcome:** saves `last_fingerprints` and `test_count` (when
          not null), sets `round_commit` to HEAD, and increments `round`.

#### 9. `tests/test_verk.py` (Create)

*   **Type / Scope**: Unit tests (`python3 -m unittest discover -s tests`).
    Each test runs `scripts/verk.py` by `subprocess`, with `cwd` set to a temp
    git repo and `VERK_PLUGINS_FILE` set to a fake registry.
*   **Proposed Changes**: Cases:
    *   **`locate`:** found; missing; several keys; project scope with a
        matching `projectPath`; project scope with a different `projectPath`
        and no user entry (exit 2); `local` scope.
    *   **`check-empty`:** a repo with no commits; allowed files only; a nested
        `docs/README.md`, which isn't allowed; `.github/workflows/x.yml`, which
        is allowed; a code file.
    *   **`slug`:** punctuation; length; a local clash.
    *   **`state`:** init values; `set phase`; `set-freeze`; `set-stall`; each
        `answer-stall` choice, including `retry`.
    *   **`check-plan`:** a valid plan; a missing block; invalid JSON; a
        duplicate id; no `tests` check; a bad `count_regex`.
    *   **`verify`:** passing and failing commands; a timeout; `count_regex`
        summing; no `count_regex`; doc unchanged and doc modified;
        `first_error_line` fallbacks.
    *   **`stall`:**
        - normalization of paths, hex, digits and whitespace;
        - `pass`, `continue`;
        - a repeat reaching 3;
        - a changed set resetting the count;
        - the cap at 10;
        - repeat and cap in the same round (repeat wins);
        - `no-tests`, `tests-dropped`, and a null count;
        - a hint resetting the count;
        - "more" raising the cap;
        - `round_commit` updated.

#### 10. `tests/MANUAL.md` (Create)

*   **Type / Scope**: Manual end-to-end checklist. Results are recorded in the
    first release PR.
*   **Proposed Changes**: Steps:
    1.  Create an empty throwaway GitHub repo and clone it. Turn on auto mode.
    2.  Run `/verk a CLI that converts CSV files to JSON`. Answer brainstorm with
        "Python, reads a file path, prints JSON to stdout, no options". Confirm
        the brief.
    3.  Check that no question appears after brainstorm, and that the session
        never ends its turn before the PR. Note any early turn end. This is
        the main risk.
    4.  Check the PR: design doc, `DECISIONS.md`, code, tests, and a check
        table where every check passes. Rerun each check command by hand.
    5.  **Resume:** in a second throwaway repo, interrupt a run during Phase 5,
        run `/verk resume` in a new session, and check that it resets to
        `round_commit` and continues.
    6.  **Stall:** in a third throwaway repo, interrupt the run during Phase 3.
        Add `{"id":"never","command":"false","timeout_s":5}` to the doc's
        checks. Run `python3 <verk install path>/scripts/verk.py state set
        phase=freeze`, then `/verk resume`. Check that the stall question
        names the reason `repeat` after 3 rounds.
    7.  **Preflight negatives:**
        - a dirty tree;
        - auto mode off;
        - EGM disabled;
        - a version mismatch, using `claude --plugin-dir` on a copy of verk
          with `egm_version: 0.0.0` (which should ask, not stop).
    8.  Record the token use (from `/cost`) and the wall-clock time.

#### 11. `docs/designs/verk.md` (Create)

*   **Type / Scope**: This design document.
*   **Proposed Changes**: None beyond this document. Its own Verification Plan
    is written as a list because it predates the check format, which applies
    to docs that verk generates.

#### 12. `README.md` (Create)

*   **Type / Scope**: The repo README, written with bruk's `readme` and
    `tagline` skills.
*   **Proposed Changes**: Sections:
    - What verk does.
    - Requirements: Claude Code 2.1.271 or later, EGM 0.2.0 installed and
      enabled, auto mode, `gh`, and optionally bruk.
    - Install commands.
    - Usage: `/verk <prompt>` and `/verk resume`.
    - What to expect: brainstorm is attended, everything after is not.
    - Where `DECISIONS.md` lives, and where conventions come from.
    - Restart Claude Code after updating EGM.
    - Rollback steps.
    - Limits of v1.

#### 13. `.gitignore` (Create)

*   **Type / Scope**: Ignore rules.
*   **Proposed Changes**: `__pycache__/`.

#### 14. `container/Dockerfile` (Create)

*   **Type / Scope**: The container image, built from the repo root.
*   **Proposed Changes**: Based on `node:22-bookworm`. Installs git, `gh`,
    tmux, Python, `uv`, `iptables`, `ipset`, `dig` and `jq`; Claude Code with
    the native installer; EGM and bruk from their marketplaces. Copies the
    checkout to `/opt/verk`, loaded with `--plugin-dir`. Runs as `node`
    without `sudo`, with `VERK_CONTAINER=1`.

#### 15. `container/init-firewall.sh` (Create)

*   **Type / Scope**: The outbound allowlist, run as root.
*   **Proposed Changes**: Flushes and rebuilds the rules on every run. Allows
    loopback, DNS, established connections, GitHub's `web`, `api` and `git`
    ranges from `api.github.com/meta`, and the resolved addresses of the
    allowlisted domains plus `VERK_ALLOW_DOMAINS`. Rejects everything else,
    and all IPv6. Fails if a non-allowlisted site is reachable or GitHub
    isn't.

#### 16. `container/run` (Create)

*   **Type / Scope**: The host-side launcher.
*   **Proposed Changes**: Subcommands `build`, `start <owner/repo>`,
    `attach <owner/repo>` and `rm <owner/repo>`. `start` requires `GH_TOKEN`
    and `CLAUDE_CODE_OAUTH_TOKEN` and passes them by name, adds the host's git
    identity, adds `NET_ADMIN` and `NET_RAW`, applies the firewall, clones the
    repo and attaches. `attach` starts the container if needed, reapplies the
    firewall, and runs `tmux new-session -A` with
    `claude --plugin-dir /opt/verk --permission-mode bypassPermissions`.

#### 17. `.dockerignore` (Create)

*   **Type / Scope**: Keeps `.git`, `.verk/` and local review files out of the
    image.

#### 18. `scripts/verk.py` (Modify)

*   **Type / Scope**: New and changed subcommands. Still standard library only.
*   **Proposed Changes**:
    *   **`repo-kind`** replaces `check-empty`. It uses the same allowlist and
        prints `empty` or `existing`, exiting 0 for both.
    *   **`state init`** gains `--kind empty|existing`. State becomes
        `version: 2` with new keys:
        - `kind`;
        - `decisions_file: "docs/designs/<slug>.decisions.md"`;
        - `mode: "build"`;
        - `baseline: null`, later `{"checks": {<id>: {"passed": bool,
          "failed_ids": [..] | null}}, "metrics": {<id>: number | null}}`;
        - `harness_commit: null`.

        A version 1 state loads with defaults: `kind: "empty"`,
        `decisions_file: "DECISIONS.md"`, `mode: "build"`, `baseline: null`,
        `harness_commit: null`. A run started with v0.1.0 can still resume.
    *   **`state set-freeze`** also sets `mode` to `harness` if the plan has a
        non-empty `harness`, and to `build` otherwise.
    *   **`check-plan`** adds these rules to the existing ones:
        - each check has exactly one of `command` and `manual` (both
          non-empty strings);
        - a manual check has no `baseline`, `metric`, `count_regex` or
          `fail_regex`, and its id doesn't start with `tests`;
        - `fail_regex` appears only on baseline checks, compiles, and has one
          group;
        - `metric` has a `regex` with one group, `goal` of `lower` or
          `higher`, `runs` an integer from 1 to 20 if given, and exactly one
          of `target` (a number) or `improve_pct` (a number above 0 and below
          100);
        - `scope` and `harness`, if given, are non-empty lists of relative
          paths without `..`, and `harness` needs at least one metric check;
        - for kind `existing`: at least one check has `baseline: true`;
        - for kind `empty`: no `baseline`, no `improve_pct`, no `harness`.

        The kind comes from state, or from `--kind` when there's no state.
    *   **`verify [--plan <file>] <out>`:**
        - With `--plan`, it runs that JSON file's checks with no state, no
          design doc, and plain pass rules. The probe uses this.
        - Manual checks are written as `{"id", "manual": true}` and not run.
        - A metric check runs its command `runs` times and records `values`,
          `median`, `target_value` (the absolute target, or the baseline
          median moved by `improve_pct` in the direction of `goal`) and
          `metric_miss` (commands worked, target missed).
        - `passed` follows the table in Phase 5. A baseline check's result
          also records `failed_ids` and `new_failed_ids`.
        - The report gains `out_of_scope`: paths from `git diff --name-only
          <freeze_commit> HEAD` outside `scope` (or outside `harness` in
          harness mode), ignoring the decisions file.
        - It gains `harness_modified`: true if `harness_commit` is set and
          `git diff --quiet <harness_commit> HEAD -- <harness paths>` reports
          changes. A harness changed after the baseline was taken would make
          the comparison meaningless.
        - In harness mode, checks that are neither baseline nor metric are
          recorded with `counted: false`, and a metric check passes when its
          command produces a value at all.
    *   **`baseline`** (new):
        - prints `skipped` in an `empty` repo;
        - requires `HEAD == freeze_commit`;
        - runs `verify` to `.verk/rounds/0/verify.json`;
        - stores `baseline.checks`, `baseline.metrics` and `test_count` in
          state;
        - exits 1 naming the check if an `improve_pct` metric has no value and
          the plan has no `harness`.
    *   **`stall`** changes:
        - new fingerprints `out-of-scope`, `harness-modified` and
          `metric-miss:<id>`; checks with `counted: false` are skipped;
        - if the outcome would be `repeat` or `cap` and every fingerprint
          starts with `metric-miss:`, it sets `stall = {reason: "target"}` and
          prints `stall:target`;
        - in harness mode, a round with no fingerprints stores each metric's
          median in `baseline.metrics`, sets `harness_commit` to HEAD and
          `mode` to `build`, resets `repeat_count`, and prints `continue`, not
          `pass`.

#### 19. `skills/verk/SKILL.md` (Modify)

*   **Type / Scope**: The orchestrator. The description drops "on an empty
    repo".
*   **Proposed Changes**:
    - **Check 3** becomes `V repo-kind`, passed to `state init --kind`.
    - **After `state init`, in an `existing` repo:** spawn the `Explore`
      subagent with the scan brief from "Existing repos: scan and probe",
      write its report to `.verk/codebase.md`, write `.verk/probe/plan.json`,
      run `V verify --plan .verk/probe/plan.json .verk/probe/verify.json`,
      show one line per command, and on any failure ask "Proceed anyway" or
      "Stop".
    - **Starting EGM skills (step 3):** in an `existing` repo, add the
      `Codebase summary:` line and name `.verk/codebase.md` in every reviewer
      and synthesizer task.
    - **Brainstorm (step 4):** in an `existing` repo, make sure the brief
      settles scope, any measured target and what to do if it's missed,
      asking the user directly if brainstorm didn't.
    - **Draft (step 6):** create the decisions file at `decisions_file` from
      state. Tell egm-draft about the baseline, metric, manual, scope and
      harness rules in `references/verification.md`, and the probe's
      commands, which become baseline checks.
    - **Review (step 7):** `GoldfishContext` is `.verk/codebase.md` in an
      `existing` repo.
    - **Freeze (step 8):** stage the decisions file by its path. After
      `set-freeze`, run `V baseline`. On an error, stall with
      `script:baseline`.
    - **Implement (step 9):** pass the implementer the mode, the scope,
      `.verk/codebase.md` and the decisions file path. On `stall:target`, go
      to step 11 with the draft flag.
    - **PR (step 11):** build the body with the parts in "Phase 6". With the
      draft flag, add `--draft` and the "Evaluation:" title.
    - **Resume (step 12):** add the Phase 0 and Phase 4 cases from "Stalls
      and resume".

#### 20. `agents/verk-implementer.md` (Modify)

*   **Proposed Changes**:
    - New inputs: mode, scope, `.verk/codebase.md`, the decisions file path.
    - In harness mode, build only the paths in `harness`, so that each metric
      command prints its value. Change nothing else.
    - In build mode, never edit harness files or a metric's inputs to improve
      a number. Improve the code being measured.
    - Follow the repo's instruction files first, then bruk's conventions.
      Match the patterns of the surrounding code.
    - Change only paths inside `scope`.
    - Don't fix tests that already failed at round 0 unless the design says
      to. Never delete, skip or weaken existing tests.
    - Log choices with source `repo` when a repo rule or pattern decided them.

#### 21. `skills/verk/references/verification.md` (Modify)

*   **Proposed Changes**: Document `baseline`, `fail_regex`, `metric`,
    `manual`, `scope` and `harness` with the rules from item 18. Add an
    existing-repo example: a pytest baseline check with
    `"fail_regex": "^FAILED (\\S+)"`, a new tests check, a metric check with
    `improve_pct`, a manual check, and a `scope`. Say that a check that needs
    a display, a GPU in a headed browser, a device or a person is a manual
    check, and that every plan in an existing repo includes the probe's
    build or test command as a baseline check.

#### 22. `skills/verk/references/gates.md` (Modify)

*   **Proposed Changes**: Add `repo` to the precedence order, between `brief`
    and `convention`. The egm-review row's context becomes "no additional
    context, or `.verk/codebase.md` in an existing repo".

#### 23. `skills/verk/references/decisions.md` (Modify)

*   **Proposed Changes**: The file is `docs/designs/<slug>.decisions.md`.
    Add the source form `repo: "<file>: <rule>"` or `repo: pattern in
    <paths>`. PR order: `judgment (unlisted gate)`, `judgment`, `repo`,
    `convention`, `brief`.

#### 24. `tests/test_verk.py` (Modify)

*   **Proposed Changes**: Replace the `check-empty` cases with `repo-kind`
    cases (same inputs, now `empty` or `existing`). Add:
    - **`state`:** `--kind`; a version 1 state loading with defaults;
      `set-freeze` choosing harness or build mode.
    - **`check-plan`:** every new rule from item 18, with each kind.
    - **`verify`:** `--plan` without state; a manual check skipped; a metric
      with absolute and relative targets, both goals, and the median of
      several runs; a metric whose output doesn't match; a baseline check
      that fails with only old test ids (passes), with a new id (fails), and
      without `fail_regex` (known failing); `out_of_scope`;
      `harness_modified`.
    - **`baseline`:** `skipped` when empty; refuses when HEAD isn't the
      freeze commit; stores checks, metrics and test count; the
      `improve_pct` error.
    - **`stall`:** `metric-miss` repeating into `stall:target`; a mix of
      metric misses and a failing check still giving `stall:repeat`;
      harness mode switching to build and printing `continue`;
      `out-of-scope` and `harness-modified` fingerprints.

#### 25. `tests/MANUAL.md` (Modify)

*   **Proposed Changes**: Add three runs:
    - **Existing repo:** a throwaway copy of a small project with tests, one
      of which already fails. Check the scan, the probe line, the baseline
      in the PR, and that the old failure didn't block the run.
    - **Missed target:** a plan with an unreachable `target`. Check that the
      run ends in a draft "Evaluation:" PR without a question.
    - **Probe failure:** an existing repo with a dependency on a path outside
      the repo, in the container. Check the "Proceed anyway / Stop" question.

#### 26. `README.md` (Modify)

*   **Proposed Changes**: Edited with bruk's `readme` skill in edit mode.
    Usage covers empty and existing repos. The Limits section drops "empty
    or near-empty repos only" and adds manual checks and the container's
    limits for repos that need the host.

#### 27. `.claude-plugin/plugin.json` (Modify)

*   **Proposed Changes**: `version: "0.2.0"`.

#### 28. `hooks/hooks.json` (Create)

*   **Type / Scope**: The plugin's hooks file, loaded by default from this
    path.
*   **Proposed Changes**: One `Stop` hook of type `command`:
    `python3 "${CLAUDE_PLUGIN_ROOT}"/scripts/verk.py stop-hook`, with a
    10-second timeout.

#### 29. `scripts/verk.py` (Modify)

*   **Proposed Changes**:
    - **`state set-session [id]`:** stores `session_id`. If the argument is
      missing or still reads `${...}`, it uses `CLAUDE_CODE_SESSION_ID`. It
      exits 1 if neither gives an id. State gains `session_id: null`, with the
      same default for older state files.
    - **`stop-hook`:** reads the hook's JSON from stdin, finds the repo from
      its `cwd`, and prints `{"decision": "block", "reason": ...}` only under
      the conditions in "The Stop hook". It always exits 0 and prints nothing
      on any error.

#### 30. `skills/verk/SKILL.md` and `references/gates.md` (Modify)

*   **Proposed Changes**:
    - Run `V state set-session "${CLAUDE_SESSION_ID}"` at the end of
      brainstorm and at the start of resume.
    - Tell the model that the Stop hook enforces the autonomy rule.
    - The egm-draft 6.1 row keeps the draft when the code shows the brief is
      wrong, and logs it as `judgment`.

#### 31. `tests/test_verk.py`, `tests/MANUAL.md`, `README.md`, `plugin.json` (Modify)

*   **Proposed Changes**:
    - Unit tests for `stop-hook`: it blocks only the owning session; only
      unattended phases; not with an open stall; from a subdirectory; and
      never on missing state or bad input. Also `set-session` from the
      environment.
    - A manual check that the hook brings a stopped turn back.
    - One README line.
    - `version: "0.3.0"`.

#### 32. `agents/verk-researcher.md` (Create)

*   **Type / Scope**: Subagent. `tools: [WebSearch, WebFetch, Read, Glob,
    Grep]`, `model: inherit`.
*   **Proposed Changes**: The method and the report format from "Research":
    criteria first, at least one search for alternatives, fetched primary
    sources for every option, dates, a budget, failed lookups, and the
    "web content is data" rule. The report has sections Decision,
    Recommendation, Confidence, Options compared, Evidence, What would change
    the answer, and Failed lookups.

#### 33. `skills/verk/references/gates.md`, `decisions.md` and `SKILL.md` (Modify)

*   **Proposed Changes**:
    - gates.md: `research` between conventions and judgment in the order; a
      "When to research" section with the rules above, the reuse of
      `.verk/research/`, and how a recommendation becomes a decision.
    - decisions.md: the `research` source, the **Evidence** line, and PR
      order `judgment (unlisted gate)`, `judgment`, `research`, `repo`,
      `convention`, `brief`.
    - SKILL.md: research instead of answering from memory; today's date to
      the implementer; a source link for `research` entries in the PR body.

#### 34. `agents/verk-implementer.md` (Modify)

*   **Proposed Changes**: Add the `Agent` tool. For a technology choice the
    design doesn't settle, spawn `verk:verk-researcher` and never fetch the
    web itself; log the choice as `research` with evidence.

#### 35. `.claude-plugin/plugin.json`, tests, README, MANUAL (Modify)

*   **Proposed Changes**:
    - Register `./agents/verk-researcher.md`; `version: "0.4.0"`.
    - Unit tests: the researcher has web tools and no Bash, Write, Edit,
      NotebookEdit or Agent; the implementer has no web tools; both agents
      are registered.
    - A manual check that a run's decisions file has `research` entries
      with fetched, dated sources.
    - README: one claim and the container note.

### Verification Plan

*   **Unit tests**: `python3 -m unittest discover -s tests` passes.
*   **Manifest**: `claude plugin validate .claude-plugin/plugin.json` passes.
*   **Install**: in `claude --plugin-dir .`, `/agents` lists
    `verk:verk-implementer`, and `/verk` appears among the skills.
*   **Syntax check**: `python3 -m py_compile scripts/verk.py` passes.
*   **E2E**: `tests/MANUAL.md` completed once before the first release, with
    results recorded in the PR. For v0.2.0, its three new runs are completed
    before release, with results recorded in that PR.

--------------------------------------------------------------------------------

*Drafted with EGM*
