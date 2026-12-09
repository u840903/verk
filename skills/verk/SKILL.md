---
name: verk
description: Takes a feature idea to a pull request with passing checks, using EGM. The user answers egm-brainstorm's questions; verk then drafts, reviews and implements without asking anything, and opens a PR with a log of its decisions. Use when the user runs /verk or asks to "use verk" on an empty repo.
argument-hint: "<feature prompt> | resume"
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
  `DECISIONS.md` format.

## 1. Arguments

- If the argument is `resume`, go to step 12.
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
3.  **Near-empty.** `V check-empty` prints `ok`. If it doesn't, stop: v1
    supports only empty or near-empty repos (README, LICENSE, `.gitignore`,
    `.gitattributes`, `.editorconfig` at the root, and anything under
    `.github/`).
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
- Run `git checkout -b verk/<slug> <start point>`.
- If `.git/info/exclude` doesn't contain the line `.verk/`, append it.
- Run `V state init --slug <slug> --base-branch <b> --egm-root <egm root>
  --egm-version <egm version>`, adding `--conventions <dir>` if you found one.

**General rules for steps 4 to 11:**
- If any `V` command exits non-zero, run
  `V state set-stall script:<command> "<its stderr>"` and go to step 10.
- If auto mode refuses any tool call in steps 6 to 11, run
  `V state set-stall refused "<the command>"` and go to step 10.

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

## 4. Phase 1: Brainstorm (attended)

- Run `V state set phase=brainstorm`.
- Run `egm-brainstorm` (step 3) with the user's prompt, exactly as EGM wrote
  it. The user answers its questions, including the readiness gate and the
  alignment check in Step 4.1.
- Do not show the Step 4 hand-off gate. Take "Proceed to egm-draft (Initialize
  formal design document)", and don't tell the user to run anything.
- If `.verk/egm/concepts_brief.md` doesn't exist, tell the user (they are
  still here) and stop.
- Tell the user, in one line, that you are taking over now and will come back
  only with a PR or a stall question. Then continue to step 6 **in the same
  turn**.

## 5. The autonomy rule (steps 6 to 11)

Read `gates.md` now, and again at the start of each phase. Re-read its rule
before you answer any EGM gate. In short:

- Never present an EGM gate to the user. Answer it from `gates.md`, log any
  choice in `DECISIONS.md`, and continue in the same turn.
- Never end your turn between the start of step 6 and either the PR or a
  stall question. Ending a turn means waiting for a human, and nobody is
  watching.
- Never call AskUserQuestion except in step 10.
- At the start of each phase, re-read `.verk/state.json` and `DECISIONS.md`
  from disk. Don't rely on what remains in the conversation.

## 6. Phase 2: Draft

- Run `V state set phase=draft`.
- If `DECISIONS.md` doesn't exist at the repo root, create it with the header
  from `decisions.md`.
- Run `egm-draft` with Context File `.verk/egm/concepts_brief.md` and target
  file `docs/designs/<slug>.md`. Answer its gates as `gates.md` says.
- Before egm-draft's Step 5, read `verification.md`, and write the Verification
  Plan in that format.
- If `docs/designs/<slug>.md` doesn't exist afterwards, run
  `V state set-stall egm:draft "design doc missing"` and go to step 10.
- Run `V check-plan`. If it fails, fix the Verification Plan in the doc and run
  it again. If it fails a second time, run
  `V state set-stall egm:draft "<errors>"` and go to step 10.

## 7. Phase 3: Review and resolve

- Run `V state set phase=review`.
- Run `egm-review` with:
  - `TargetFile` = `docs/designs/<slug>.md`;
  - `GoldfishContext` = "no additional context";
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
- Run `git add docs/designs/<slug>.md DECISIONS.md`, adding any design index
  file egm-draft changed (for example `docs/designs/README.md`). Never use
  `git add -A`.
- Run `git commit -m "docs: design for <slug>"`.
- Run `V state set-freeze`.

From here on, EGM's design-only rule no longer applies: you may write
production code (through the implementer).

## 9. Phase 5: Implement loop

- Run `V state set phase=implement`. Read `round` (call it `n`), `hints` and
  `conventions` with `V state get`.
- Spawn `verk:verk-implementer` with:
  - the round number `n`;
  - the absolute path of the design doc, and `freeze_commit` from state;
  - the conventions directory, or "none";
  - the path `.verk/rounds/<n-1>/verify.json`, if it exists;
  - the hints, if any.
- If the implementer's last line `refused:` lists commands, run
  `V state set-stall refused "<commands>"` and go to step 10.
- If `git status --porcelain` prints anything, spawn the implementer once more
  with: "Commit your work by explicit path; change nothing else." If it still
  prints anything, run `V state set-stall uncommitted "<paths>"` and go to
  step 10.
- Run `V verify .verk/rounds/<n>/verify.json`, then
  `V stall .verk/rounds/<n>/verify.json`. Act on the output of `stall`:
  - `pass`: go to step 11.
  - `continue`: start step 9 again with the next round.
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
- Run `gh pr view verk/<slug> --json state,url`. If it shows `"state": "OPEN"`,
  run `V state set phase=done`, give the URL, and end.
- Run `git push -u origin verk/<slug>`.
- Write `.verk/pr_body.md` with four parts:
  1.  One paragraph summarizing the design doc's Overview.
  2.  `## Decisions to review`: the entries from `DECISIONS.md`, ordered by
      source (`judgment (unlisted gate)`, `judgment`, `convention`, `brief`)
      and then by D number. Give each as one line with its question and
      choice, linking to `DECISIONS.md` for the rest.
  3.  `## Checks`: a table of every check in the last `verify.json`, with
      pass or fail. If `test_count` is null, add: "No test count was
      reported, so the tests-dropped guard was skipped."
  4.  Links to `docs/designs/<slug>.md` and `DECISIONS.md`.
- Run `gh pr create --base <base_branch> --head verk/<slug> --title "<the
  design doc's H1>" --body-file .verk/pr_body.md`.
- Run `V state set phase=done`. End with the PR URL as your last line.

## 12. Resume

- Run `V state get`. If it fails, tell the user there is no verk run in this
  repo, and stop.
- Re-run preflight check 1, and the `gh repo view` and `gh auth status` parts
  of check 2. Don't check for a clean tree yet. If the phase is `preflight`,
  `brainstorm`, `draft` or `review`, also re-run check 4.
- Then clean up and continue, by phase:
  - **`preflight` or `brainstorm`:** go to step 4.
  - **`draft` or `review`:** ask once: "Discard the unfinished design and
    restart drafting from the brief?"
    - On yes, run `git checkout -- . && git clean -fd -- docs DECISIONS.md`,
      then go to step 6.
    - On no, stop.
  - **`freeze`:** go to step 8.
  - **`implement`:** run `git reset --hard <round_commit> && git clean -fd`.
    If `stall` is set, go to step 10. Otherwise go to step 9.
  - **`pr`:** go to step 11.
  - **`stopped` or `done`:** tell the user, and stop.
