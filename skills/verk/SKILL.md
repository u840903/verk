---
name: verk
description: Takes a feature idea to a pull request with passing checks, using EGM. The user answers egm-brainstorm's questions; verk then drafts, reviews and implements without asking anything, and opens a PR with a log of its decisions. Works in empty repos and existing codebases, keeping existing checks passing and measuring targets against a baseline. Use when the user runs /verk or asks to "use verk" on a repo.
argument-hint: "<feature prompt> | resume | live"
---

# verk

You take a feature prompt to an open pull request. The user is involved in
preflight and brainstorm. After that you ask nothing, unless the run stalls.

The design behind this skill is `docs/designs/verk.md` in the verk repo.

`V` below means `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/verk.py"`. Always run
it with the target repo as the working directory. It prints JSON or one word.

References, read when the steps say so:
- `${CLAUDE_PLUGIN_ROOT}/skills/verk/references/gates.md`: the autonomy rule
  and the fixed answers to EGM's gates.
- `${CLAUDE_PLUGIN_ROOT}/skills/verk/references/verification.md`: the
  Verification Plan format.
- `${CLAUDE_PLUGIN_ROOT}/skills/verk/references/decisions.md`: the
  decisions file format.

**The decisions file** is the path in `decisions_file` in `.verk/state.json`
(`docs/designs/<slug>.decisions.md`; runs started by verk 0.1.0 use
`DECISIONS.md`). Wherever this skill says "the decisions file", use that path.

**The repo kind** is `empty` or `existing` (check 3). Steps marked
"existing repo" apply only when it's `existing`.

## 1. Arguments

- If the argument is `resume`, go to step 12.
- If the argument is `live` (or `live stop`), do what `/verk:live` does: run
  `V live` (or `V live stop`) and give the URL it prints, then end.
- Anything else is the feature prompt.
- If there is no argument, ask the user for the feature prompt.

## 2. Phase 0: Preflight (attended)

Run these checks in order. Stop at the first failure, with one line that names
the check and its fix. Create nothing until every check passes.

1.  **Permissions.** Pass if either holds:
    - `printenv VERK_CONTAINER` prints `1`. verk's container (`container/run`)
      sets it and starts Claude in bypass mode behind an outbound firewall.
    - Your context has Claude Code's notice that auto mode is active.

    Otherwise stop: "Turn on auto mode (Shift+Tab), or run verk in its
    container (`container/run`), then run /verk again."
2.  **Repo.**
    - `git status --porcelain` prints nothing.
    - `gh repo view` succeeds, which means `origin` is on GitHub.
    - `gh auth status` succeeds.
3.  **Repo kind.** Run `V repo-kind` and call the result `<kind>`. Both
    `empty` and `existing` continue.
4.  **EGM.**
    - `V locate egm` succeeds.
    - Your list of available agent types includes `egm:egm-zoom-out`. If it
      doesn't, stop: "Enable EGM with `claude plugin enable egm@egm` and
      restart Claude Code."
    - Compare the version with `egm_version` in `gates.md`. If they differ,
      ask once: "verk was written for EGM <pinned>; EGM <installed> is
      installed. Proceed anyway?" Stop on no.
5.  **Conventions.** Run `V locate bruk`.
    - If it succeeds and `<root>/skills/conventions/SKILL.md` exists, use
      `<root>/skills/conventions` as the conventions directory.
    - Otherwise say: "No bruk conventions found; choices will be logged as
      judgment." Continue.

Then set up the run:

- Run `V slug "<prompt>"`, and call the result `<slug>`.
- **Base branch.**
  - If `git rev-parse HEAD` succeeds, set `<b>` from
    `gh repo view --json defaultBranchRef -q .defaultBranchRef.name`, run
    `git fetch origin <b>`, and set the start point to `origin/<b>`.
  - If it fails, the repo has no commits. Ask once with AskUserQuestion:
    "This repo has no commits. May verk push an empty initial commit to
    `main` so the PR has a base?"
    - On yes, run `git checkout -b main && git commit --allow-empty -m
      "Initial commit" && git push -u origin main`, set `<b>` to `main`, and
      set the start point to `main`.
    - On no, stop.
- Run `git checkout -b verk/<slug> <start point>`. This works from any
  checkout, including a detached HEAD.
- If `.git/info/exclude` doesn't contain the line `.verk/`, append it.
- Run `V state init --slug <slug> --kind <kind> --base-branch <b> --egm-root
  <egm root> --egm-version <egm version>`, adding `--conventions <dir>` if you
  found one.
- Run `V state set-session "${CLAUDE_SESSION_ID}"`, so the live view knows
  this run's session from the start. If it fails, continue: step 4 records
  the session again.
- **Existing repo:** do the scan and the probe (step 2a) before going on.

**General rules for steps 4 to 11:**
- If any `V` command exits non-zero, run
  `V state set-stall script:<command> "<its stderr>"` and go to step 10.
- If auto mode refuses any tool call in steps 6 to 11, run
  `V state set-stall refused "<the command>"` and go to step 10.

## 2a. Existing repo: scan and probe (attended)

**Scan.** Tell the user in one line that you are reading the codebase. Spawn
one `Explore` agent with this task, filling in the repo path:

> Read the repository at <absolute repo path> and report, in Markdown, with
> these sections. Report only what the files show; never invent a command.
> 1. **Stack and layout:** languages, frameworks, packages and their
>    managers, main entry points. In a monorepo, its units (for example
>    `packages/<name>/`).
> 2. **Repo instructions:** every rule in `CLAUDE.md`, `AGENTS.md`,
>    `CONTRIBUTING.md` and nested `CLAUDE.md` files, quoted, with file and
>    line.
> 3. **Commands:** how to install, build, test, lint and run, from manifests
>    (`package.json` scripts, `pyproject.toml`, `Makefile`, `Cargo.toml` and
>    so on) and docs. For each, how to tell it worked. Say which are slow.
> 4. **Tests:** the runner, where tests live, roughly how many, and the line
>    format a failing test prints (for example pytest's `FAILED <id>`). Write
>    "none found" if there are none.
> 5. **Environment needs:** anything a fresh machine lacks: dependencies
>    outside the repo (such as `file:../x` paths), services, secrets, GPUs,
>    displays, browsers, tools such as `ffmpeg`.
> 6. **Patterns:** conventions the code follows consistently (naming, error
>    handling, module layout, test style), with one example path each.
> 7. **Open points:** what you couldn't tell.

Write its report to `.verk/codebase.md`, under the heading `# Codebase
summary (from a scan; verify against the code)`.

**Probe.** Write `.verk/probe/plan.json` in the Verification Plan format with
the install, build and test commands from the report's Commands section, in
that order, each with a generous `timeout_s`. Leave out commands that start a
long-running server or need a display. If there are none, skip the probe and
say "No build or test commands found."

Run `V verify --plan .verk/probe/plan.json .verk/probe/verify.json`. Show the
user one line per command: its id, pass or fail, and for a failure its
`first_error_line`.

- If every command passes, continue.
- If any fails, ask once with AskUserQuestion: "These commands fail on the
  base branch here. Proceed anyway, or stop to fix the environment?" with
  the choices "Proceed anyway" (for example, tests that already fail on the
  base branch; they become part of the baseline) and "Stop" (for example, a
  dependency outside the repo). On Stop, tell the user the branch and state
  are kept and `/verk resume` will scan and probe again, then end.

## 3. How to run an EGM skill

EGM's skills can't be started with the Skill tool. To run one:

1.  Read `<egm root>/docs/claude.md`, then `<egm root>/skills/<name>/SKILL.md`.
    The skill folders use hyphens, for example `skills/egm-draft/`.
2.  Resolve paths in both files, and in every file they point to, like this:
    - `${CLAUDE_PLUGIN_ROOT}` means `<egm root>`, not verk's root.
    - Bare paths that start with `agents/`, `resources/` or `docs/` resolve
      against `<egm root>`.
    - Bare paths that start with `references/` resolve against
      `<egm root>/skills/<name>/`.
    - Markdown links resolve against the folder of the file that contains
      them.
3.  Follow the skill in this thread. Treat `EGM artifact directory: .verk/egm`
    as part of its input, so EGM writes briefs and reports there, not in the
    repo root.
4.  Spawn EGM's reviewers and synthesizer as their registered agent types
    (`egm:egm-synthesizer`, `egm:egm-design` and so on). In every task you give
    them, name the artifact directory `.verk/egm`, give the absolute path of
    the target, and give absolute paths for personas and standards under
    `<egm root>`.
5.  **Existing repo:** also treat `Codebase summary: .verk/codebase.md (read
    it; verify claims against the code)` as part of the skill's input, and
    give the absolute path of `.verk/codebase.md` in every reviewer and
    synthesizer task. The summary can be wrong; the code is the truth.
6.  **Reviewer result files**, for the live view's agent list. Whoever
    dispatches EGM reviewers saves each reviewer's returned findings,
    unchanged, to `.verk/egm/reviewers/<phase>-<reviewer>-<n>.md`:
    - `<phase>` is verk's phase: `brainstorm`, `draft` or `review`.
    - `<reviewer>` is the registered type without `egm:`, for example
      `egm-zoom-out`.
    - `<n>` is EGM's stage number (5 to 9) in draft and review, and `1` in
      brainstorm.
    - If the name exists, add `-2`, `-3` and so on. Never overwrite a file.

    In brainstorm, the synthesizer dispatches the reviewers, so its task text
    names these files and tells it to write each one as soon as that
    reviewer returns. When you dispatch reviewers yourself (draft and review
    stages), write the files yourself. Example:
    `.verk/egm/reviewers/review-egm-zoom-out-8.md`.

## 4. Phase 1: Brainstorm (attended)

- Run `V state set phase=brainstorm`.
- Run `egm-brainstorm` (step 3) with the user's prompt, exactly as EGM wrote
  it. The user answers its questions, including the readiness gate and the
  alignment check in Step 4.1.
- In the synthesizer's task text, include step 3 item 6: it saves each
  reviewer's findings to `.verk/egm/reviewers/brainstorm-<reviewer>-1.md`
  (absolute path), adding `-2`, `-3` if the name exists.
- **Existing repo:** before the alignment check in Step 4.1, make sure the
  brief settles these, and ask the user yourself about any it doesn't (they
  are still here):
  - **Scope:** the paths the run may change, or "the whole repo". Suggest
    the unit the prompt names, and point to any repo instruction that limits
    where work may happen.
  - **Measured target**, if the goal is one (speed, size, memory, frame
    time): the metric, how it can be measured by a command, and whether the
    target is a fixed value or a percentage better than today. If only real
    hardware or a person can measure it, say it will be a manual check.
  - **If the target is missed:** what should happen to the feature, for
    example "keep the best version" or "remove it".

  Make sure these answers are in `.verk/egm/concepts_brief.md`.
- Do not show the Step 4 hand-off gate. Take "Proceed to egm-draft (Initialize
  formal design document)", and don't tell the user to run anything.
- If `.verk/egm/concepts_brief.md` doesn't exist, tell the user (they are
  still here) and stop.
- Run `V state set-session "${CLAUDE_SESSION_ID}"`. This lets verk's Stop
  hook keep this session (and only this one) from ending its turn while the
  run is unattended.
- Tell the user, in one line, that you are taking over now and will come back
  only with a PR or a stall question. Then continue to step 6 **in the same
  turn**.

## 5. The autonomy rule (steps 6 to 11)

Read `gates.md` now, and again at the start of each phase. Re-read its rule
before you answer any EGM gate. In short:

- Never present an EGM gate to the user. Answer it from `gates.md`, log any
  choice in the decisions file, and continue in the same turn.
- Never end your turn between the start of step 6 and either the PR or a
  stall question. Ending a turn means waiting for a human, and nobody is
  watching. verk's Stop hook enforces this: if you try to stop in these
  phases without an open stall, it sends you back with a reminder. Follow
  it; don't argue with it.
- Never call AskUserQuestion except in step 10.
- Research technology choices instead of answering them from memory, as
  `gates.md` says under "When to research". Today's date for the
  researcher is the date in your context.
- At the start of each phase, re-read `.verk/state.json` and the decisions
  file from disk (and `.verk/codebase.md` in an existing repo). Don't rely on what remains in the conversation.

## 6. Phase 2: Draft

- Run `V state set phase=draft`.
- If the decisions file doesn't exist, create it with the header from
  `decisions.md`.
- Run `egm-draft` with Context File `.verk/egm/concepts_brief.md` and target
  file `docs/designs/<slug>.md`. Answer its gates as `gates.md` says.
- Before egm-draft's Step 5, read `verification.md`, and write the Verification
  Plan in that format. **Existing repo:** include the probe's build and test
  commands (from `.verk/probe/plan.json`) as `baseline` checks, with a
  `fail_regex` for the test runner; put every check that needs a display, a
  headed browser, a device or a person in as a manual check; and add the
  `scope`, metric checks and `harness` that the brief calls for.
- If `docs/designs/<slug>.md` doesn't exist afterwards, run
  `V state set-stall egm:draft "design doc missing"` and go to step 10.
- Run `V check-plan`. If it fails, fix the Verification Plan in the doc and run
  it again. If it fails a second time, run
  `V state set-stall egm:draft "<errors>"` and go to step 10.

## 7. Phase 3: Review and resolve

- Run `V state set phase=review`.
- Run `egm-review` with:
  - `TargetFile` = `docs/designs/<slug>.md`;
  - `GoldfishContext` = "no additional context" in an empty repo, or the
    absolute path of `.verk/codebase.md` in an existing repo;
  - `Step` = `uninterrupted`.
- If `.verk/egm/consolidated_review_report.md` doesn't exist, run
  `V state set-stall egm:review "consolidated report missing"` and go to
  step 10.
- Check every stage report in `.verk/egm/`. If any has a non-empty `Failed
  Reviewers` section, or a `Reviewer Status` row marked `not run`, run
  `V state set-stall egm:review "<reviewer names>"` and go to step 10.
- Run `egm-resolve` with:
  - `TargetFile` = the design doc;
  - `LineRange` = "full file";
  - `FindingsList` = the Blockers and Majors from the consolidated report.

  Answer its Step 4 gate with the resolve instruction from `gates.md`. Do not
  run a second review.
- Run `V check-plan` again, with the same fix-once rule as step 6.

## 8. Phase 4: Freeze

- Run `V state set phase=freeze`.
- Run `git add docs/designs/<slug>.md <decisions file>`, adding any design
  index file egm-draft changed (for example `docs/designs/README.md`). Never
  use `git add -A`.
- Run `git commit -m "docs: design for <slug>"`.
- Run `V state set-freeze`.
- Run `V baseline`. In an empty repo it prints `skipped`. In an existing repo
  it runs the plan on the base code as round 0 and records the result. If it
  exits non-zero, run `V state set-stall script:baseline "<its stderr>"` and
  go to step 10.

From here on, EGM's design-only rule no longer applies: you may write
production code (through the implementer).

## 9. Phase 5: Implement loop

- Run `V state set phase=implement`. Read `round` (call it `n`), `hints` and
  `conventions` with `V state get`.
- Spawn `verk:verk-implementer` with:
  - the round number `n`;
  - the absolute path of the design doc, and `freeze_commit` from state;
  - the conventions directory, or "none";
  - the decisions file path;
  - the mode from state (`harness` or `build`), and the plan's `scope` and
    `harness`, if any;
  - in an existing repo, the absolute path of `.verk/codebase.md`;
  - the path `.verk/rounds/<n-1>/verify.json`, if it exists (in round 1 of
    an existing repo, `.verk/rounds/0/verify.json`, the baseline);
  - the hints, if any;
  - today's date, for any research it needs.
- If the implementer's last line `refused:` lists commands, run
  `V state set-stall refused "<commands>"` and go to step 10.
- If `git status --porcelain` prints anything, spawn the implementer once more
  with: "Commit your work by explicit path; change nothing else." If it still
  prints anything, run `V state set-stall uncommitted "<paths>"` and go to
  step 10.
- Run `V verify .verk/rounds/<n>/verify.json`, then
  `V stall .verk/rounds/<n>/verify.json`. Act on the output of `stall`:
  - `pass`: go to step 11.
  - `continue`: start step 9 again with the next round. (After a harness
    round, the mode is now `build`, and the next round builds the rest.)
  - `stall:target`: the only failures are missed metric targets. Don't ask
    anything. Go to step 11 as an **evaluation** PR.
  - `stall:repeat` or `stall:cap`: go to step 10.

## 10. Stall

Read `stall` from `V state get`. Ask one AskUserQuestion with the choices for
its reason:

| Reason | Choices |
| :--- | :--- |
| `repeat`, `cap` | "Hint and continue" (hint as write-in text), "More rounds", "Stop" |
| `refused`, `uncommitted` | "Hint and continue", "Stop" |
| `egm:<phase>`, `script:<cmd>` | "Retry phase", "Stop" |

- For `repeat` and `cap`, the question names the failing check ids, their
  `first_error_line` (from the last `verify.json`) and the rounds run.
- For other reasons, it shows `stall.detail`.

`STALL_CHOICES` in `scripts/verk_live.py` mirrors this table for the live
view's stall card; a test keeps the two equal, so change both together.

Record the answer with `V state answer-stall hint "<text>"`,
`V state answer-stall more`, `V state answer-stall retry` or
`V state answer-stall stop`.

- On Stop: tell the user the branch `verk/<slug>` is kept, and end.
- Otherwise go to the step for the phase in `.verk/state.json`:
  - `draft`: step 6.
  - `review`: step 7.
  - `implement`: first run `git reset --hard <round_commit> && git clean
    -fd`, then go to step 9.

## 11. Phase 6: Pull request

- Run `V state set phase=pr`.
- This is an **evaluation PR** if `stall.reason` in `V state get` is
  `target`. Decide this from state, not from memory, so a resumed run gets it
  right.
- Run `gh pr view verk/<slug> --json state,url`. If it shows `"state": "OPEN"`,
  run `V state set-pr <url>`, then `V state set phase=done`, give the URL,
  and end.
- Run `git push -u origin verk/<slug>`.
- Write `.verk/pr_body.md` with these parts, leaving out any marked "if any"
  that has nothing to show:
  1.  One paragraph summarizing the design doc's Overview. For an evaluation
      PR, add one sentence: the target wasn't reached in <n> rounds, and
      closing this PR rejects the change.
  2.  `## Known failing` (existing repo, if any): from
      `.verk/rounds/0/verify.json`, baseline checks that failed on the base
      branch with no test ids (they couldn't block the run), and the test
      ids that already failed there.
  3.  `## Decisions to review`: the entries from the decisions file, ordered
      by source (`judgment (unlisted gate)`, `judgment`, `research`, `repo`,
      `convention`, `brief`) and then by D number. Give each as one line with
      its question and choice, linking to the decisions file for the rest.
      For `research` entries, add the strongest source's link.
  4.  `## Checks`: a table of every check in the last `verify.json`, with
      pass or fail; manual checks are left out here. In an existing repo, add
      a "Base" column from round 0. For metric checks, show the baseline
      median, the final median and the target. If `test_count` is null, add:
      "No test count was reported, so the tests-dropped guard was skipped."
      For an evaluation PR, replace this with a table of each metric's median
      by round, from `.verk/rounds/*/verify.json`, starting at round 0 (or
      the harness round), with the target, followed by the other checks'
      status.
  5.  `## Manual checks` (if any): a task list (`- [ ] <id>: <manual text>`)
      for the user, since verk couldn't run them.
  6.  `## Scope` (if the plan has one): its paths, and "Nothing outside these
      paths changed."
  7.  Links to `docs/designs/<slug>.md` and the decisions file.
- Run `gh pr create --base <base_branch> --head verk/<slug> --title "<the
  design doc's H1>" --body-file .verk/pr_body.md`. For an evaluation PR, add
  `--draft` and use the title "Evaluation: <the design doc's H1>".
- Run `V state set-pr <the PR URL>`.
- Run `V state set phase=done`. End with the PR URL as your last line.

## 12. Resume

- Run `V state get`. If it fails, tell the user there is no verk run in this
  repo, and stop.
- Run `V state set-session "${CLAUDE_SESSION_ID}"`, so the Stop hook follows
  the run into this session.
- Re-run preflight check 1, and the `gh repo view` and `gh auth status` parts
  of check 2. Don't check for a clean tree yet. If the phase is `preflight`,
  `brainstorm`, `draft` or `review`, also re-run check 4.
- Then clean up and continue, by phase:
  - **`preflight` in an existing repo:** run step 2a again, then go to
    step 4.
  - **`preflight` or `brainstorm`:** go to step 4.
  - **`draft` or `review`:** ask once: "Discard the unfinished design and
    restart drafting from the brief?"
    - On yes, run `git checkout -- . && git clean -fd -- docs <decisions
      file>`, then go to step 6.
    - On no, stop.
  - **`freeze`:** if `freeze_commit` is set, the kind is `existing` and
    `.verk/rounds/0/verify.json` is missing, run `V baseline` and go to step
    9. Otherwise go to step 8.
  - **`implement`:** run `git reset --hard <round_commit> && git clean -fd`.
    If `stall` is set with reason `target`, go to step 11 as an evaluation
    PR. If it's set with another reason, go to step 10. Otherwise go to step
    9.
  - **`pr`:** go to step 11.
  - **`stopped` or `done`:** tell the user, and stop.
