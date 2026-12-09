# verk

*   **Author:** u840903
*   **Status:** Proposed
*   **Date:** 2026-12-09

--------------------------------------------------------------------------------

## Overview

verk is a Claude Code plugin with one skill, `/verk`. It takes a feature idea
to an open pull request whose tests and Verification Plan checks pass. The
user is involved at the start, and again only if the run stalls.

The user runs `/verk <prompt>` inside an existing git repository, using the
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
*   **Every autonomous decision is visible.** The PR includes `DECISIONS.md`.
    Each entry names the gate, the options, the choice, and its source.
*   **Runs can be resumed.** Progress is saved to a state file, so a run
    interrupted by a closed session or a stall can continue in a new session.
*   **Runs are capped.** A cap of 10 implementation rounds stops a run that
    isn't converging. The user can raise it by 5 when asked at a stall.
*   **Reuse, not copies.** verk uses EGM's installed skills, agents, templates
    and standards. Its one EGM-derived file is a short gate table.

## Non-Goals

*   **Existing codebases.** v1 supports only empty or near-empty repositories,
    as defined in Phase 0.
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

*   **Given**: A GitHub repo cloned locally that is empty or near-empty (see
    Phase 0). EGM is installed and enabled. The session is in auto mode. `gh` is
    logged in.
*   **When**: The user runs `/verk a CLI that converts CSV files to JSON`,
    passes preflight, answers brainstorm's questions, confirms the brief, and
    walks away.
*   **Then**: When the user comes back there is an open PR from a `verk/<slug>`
    branch. It contains the design doc, `DECISIONS.md`, the code and the tests.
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

## Technical Plan (Architecture)

### Decisions made while drafting

| Decision | Choice |
| :--- | :--- |
| How verk drives EGM | Follow EGM's SKILL.md files in the main thread. One general rule plus a short table of fixed answers replaces EGM's human gates. |
| Locating EGM and bruk | Read `installPath` and `version` from Claude Code's plugin registry, `~/.claude/plugins/installed_plugins.json`. |
| Conventions | bruk's `skills/conventions/SKILL.md` and `<language>.md`, read as plain files from bruk's `installPath`. A notice is shown if either is missing. |
| Stall | Defined once, in "Stalls and resume". |
| Permissions | Auto mode is required. A refused command leads to a stall. |
| Verification | A script (`verk.py verify`) runs the design doc's checks. |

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
| 0 Preflight | `preflight` | main thread, attended | branch, `.verk/state.json` | all checks pass, or verk stops |
| 1 Brainstorm | `brainstorm` | main thread, attended | `.verk/egm/concepts_brief.md` | the user confirms alignment in egm-brainstorm Step 4.1 |
| 2 Draft | `draft` | main thread | `docs/designs/<slug>.md`, `DECISIONS.md` | design doc saved |
| 3 Review+Resolve | `review` | main thread + EGM reviewer agents | reports in `.verk/egm/`, fixed design doc, `DECISIONS.md` | one resolve pass done |
| 4 Freeze | `freeze` | main thread | one commit, `freeze_commit` in state | design doc and decisions committed |
| 5 Implement loop | `implement` | implementer subagent + `verk.py verify` | code, tests, `DECISIONS.md`, commits, `.verk/rounds/<n>/` | verify passes, or stall |
| 6 Pull request | `pr` | main thread | pushed branch, PR | PR opened, then `done` |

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
3.  **The repo is empty or near-empty.** Every tracked file must match the
    allowlist:
    - root-level `README*`, `LICENSE*`, `.gitignore`, `.gitattributes` and
      `.editorconfig`;
    - anything under `.github/`.

    This is the only definition of "near-empty" in this document.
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

It creates the branch `verk/<slug>`. It adds `.verk/` to `.git/info/exclude`
(only if the line isn't there already), so working files never reach the PR
and `.gitignore` isn't touched. Finally it initializes `.verk/state.json`.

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

**Phase 1 (Brainstorm)** runs as EGM wrote it, with the user's prompt. The
user answers all its questions, including the readiness gate and the
alignment check in Step 4.1. verk doesn't show the Step 4 hand-off gate. It
takes "Proceed to egm-draft (Initialize formal design document)" and
continues to Phase 2 in the same turn, without telling the user to run
anything. That is the last time the user is involved in a normal run.

**Phases 2 and 3** follow `egm-draft`, then `egm-review` with
`Step: uninterrupted` and "no additional context", then `egm-resolve` on the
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

**How a gate is answered:**

1.  **Fixed answers** from the gate table (`references/gates.md`), for the few
    gates whose answer is the same every run.
2.  **Approval and consensus gates** (section approvals, "confirm context",
    "proceed to the next step") are approved.
3.  **Every other choice** is answered from, in order:
    - a decision recorded in the brainstorm brief;
    - a rule in bruk's conventions files;
    - verk's own judgment.

    The brief comes first because it holds the user's specific decision for
    this feature, while a convention is a general rule.
4.  **Answers from step 3 are written to `DECISIONS.md`** before continuing:
    the skill, the gate, the options, the choice, and its source (`brief`,
    `convention`, `judgment`, or `judgment (unlisted gate)` for a gate the
    table doesn't name). Fixed answers and approvals aren't logged, because
    they're the same every run.

The gate table has these rows and no others:

| Skill | Step | Gate | Answer |
| :--- | :--- | :--- | :--- |
| egm-brainstorm | 4 | Hand-off | "Proceed to egm-draft (Initialize formal design document)", continue in the same turn |
| egm-draft | 1.5 | Author fallback (asked only after brief, `git config` and `GIT_AUTHOR_NAME` fail) | "verk" |
| egm-draft | 6.1 | Reconcile against the brief | Follow the brief; log each contradiction as a `brief` entry |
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

verk stages the design doc, `DECISIONS.md` and any design index file
egm-draft edited, by explicit path. It commits them as
`docs: design for <slug>`, and records the commit as `freeze_commit` in state.
From here on the design doc is read-only. `verk.py verify` fails a round with
the fingerprint `design-doc-modified` if `git diff --quiet <freeze_commit> --
<doc>` reports changes.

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
the doc doesn't cover to `DECISIONS.md`, and commits by explicit path. It
may not edit the design doc, or delete, skip or weaken tests. Its last line
lists any commands auto mode refused.

The main thread then runs `verk.py verify`, which runs every check and writes
`.verk/rounds/<n>/verify.json`. Then it runs `verk.py stall`, which turns
failures into fingerprints, updates `state.json`, and prints `pass`,
`continue` or `stall:<reason>`. Counting and pass/fail are done in code, so
they survive compaction and give the same result on the same input.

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

*   **Phases 1 to 3.** verk discards the uncommitted design doc,
    `DECISIONS.md` and any index edit, after the user confirms, so a clean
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
design doc's H1. The body, built from `DECISIONS.md` and the last
`verify.json`, has four parts:
1.  A one-paragraph summary taken from the design doc's Overview.
2.  **Decisions to review**: `judgment` entries first, then `brief` and
    `convention` entries.
3.  A table of checks with pass or fail. If no test count was reported, the
    table says that the "tests dropped" guard was skipped.
4.  Links to the design doc and `DECISIONS.md`.

### State file

`.verk/state.json` holds everything a resumed run needs:
- the phase, the slug, the branch and the base branch;
- EGM's root and version, and the conventions directory;
- the design doc path and `freeze_commit`;
- the round counters and `round_commit`;
- the last fingerprints and the test count;
- any open stall, and the user's hints.

Only `scripts/verk.py` writes it.

### Plugin layout (the v1 footprint)

```text
.claude-plugin/plugin.json             plugin manifest
.claude-plugin/marketplace.json        lets the repo be added as a marketplace
skills/verk/SKILL.md                   the orchestrator
skills/verk/references/gates.md        autonomy rule and fixed-answer table
skills/verk/references/verification.md Verification Plan check format
skills/verk/references/decisions.md    DECISIONS.md entry format
agents/verk-implementer.md             implementer subagent
scripts/verk.py                        locate, check-empty, slug, state, check-plan, verify, stall
tests/                                 unit tests and a manual checklist
docs/designs/verk.md                   this design
container/                             optional isolated runner: Dockerfile, firewall, run script
README.md
```

That's one skill, one agent, one script and three short reference files. Use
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
*   **Limits.** The image is Linux. Toolchains beyond Node and Python are
    installed by the run, inside the allowlist, or added to the image.

### Risks

*   **The model may follow EGM over verk.** EGM's prompts insist on human
    answers. If the model ends its turn at a gate anyway, the run waits with
    nobody watching until the user returns. *Mitigation:* the autonomy rule
    names each overridden EGM rule and is re-read before every gate. It can't
    be ruled out, and the manual test checks for it.
*   **An EGM update changes gates.** *Mitigation:* the general rule answers any
    gate it doesn't know, and logs it as `judgment (unlisted gate)`. A version
    mismatch is raised at preflight while the user is present.
*   **Auto mode detection is a model judgment.** *Mitigation:* preflight is
    attended, so a missed detection surfaces as a prompt the user sees before
    walking away. A prompt that appears later isn't covered.
*   **Self-approval and weak tests.** The model writes the design, the checks
    and the tests. Tests that pass trivially are not caught. *Mitigation:*
    none beyond visibility. `DECISIONS.md` and the checks are in the PR for
    review.
*   **Model-written code runs on the user's machine.** *Mitigation:* auto mode's
    classifier judges each command, the repo starts empty, and verk pushes only
    its own branch. For stronger isolation, the user runs verk in its container
    (see "Running in a container"), where the code can't reach the host's files
    and outbound traffic is limited to an allowlist.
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
    `DECISIONS.md` and the frozen design doc make the choices reviewable in the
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

--------------------------------------------------------------------------------

## Non-Functional Requirements

*   **Security & permissions**: verk never edits permission settings. On the
    host, model-written code and check commands run under auto mode's
    classifier. In verk's container they run in bypass mode, isolated from the
    host's files, behind an outbound allowlist, with a GitHub token scoped to
    the one target repo. verk pushes only `verk/<slug>`, plus, with consent, one empty
    initial commit to `main` in a repo with no commits. It never merges.
*   **Cost**: Phase 1 runs about 8 agents (a synthesizer and 7 reviewers).
    Phase 3 runs 10 reviewers plus up to 4 synthesizers, more if a synthesizer
    runs two instances of a reviewer. Phase 5 runs up to 10 implementers. The
    main thread runs throughout. The round cap bounds the
    implementation cost. The manual test records the actual token use.
*   **Rollback**: Close the PR, delete the remote branch, then delete the local
    branch and `.verk/`. An initial commit pushed to `main` stays.

--------------------------------------------------------------------------------

### Future Improvements

*   Existing codebases, with tests already failing on the base branch counted
    as the baseline.
*   A scoped drift check against verk's own design doc.
*   A report-only code review before the PR, using egm-lite's diff-review
    rubric.
*   `--brief <file>` to start from a saved brief, which also allows a scripted
    end-to-end test.
*   A script that checks `gates.md` against the pinned EGM version.
*   Proposing a gate-delegation mode to EGM upstream.

--------------------------------------------------------------------------------

## Detailed Implementation Plan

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

### Verification Plan

*   **Unit tests**: `python3 -m unittest discover -s tests` passes.
*   **Manifest**: `claude plugin validate .claude-plugin/plugin.json` passes.
*   **Install**: in `claude --plugin-dir .`, `/agents` lists
    `verk:verk-implementer`, and `/verk` appears among the skills.
*   **Syntax check**: `python3 -m py_compile scripts/verk.py` passes.
*   **E2E**: `tests/MANUAL.md` completed once before the first release, with
    results recorded in the PR.

--------------------------------------------------------------------------------

*Drafted with EGM*
