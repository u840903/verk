# Manual end-to-end test

Run this once before each release, and record the results in the release PR.
Use throwaway GitHub repos; each step that says "new repo" means a fresh one.

## Setup

- Claude Code 2.1.271 or later, EGM 0.2.0 installed and enabled, `gh` logged
  in.
- Load this checkout: `claude --plugin-dir /path/to/verk`.
- Turn on auto mode in the session.

## 1. Happy path (new repo)

1.  Create an empty GitHub repo, clone it, `cd` into it, and start Claude Code
    there with the plugin loaded.
2.  Run `/verk a CLI that converts CSV files to JSON`.
3.  Agree to the empty initial commit. Answer brainstorm with: "Python, reads a
    file path, prints JSON to stdout, no options." Confirm the brief.
4.  Walk away. When you come back, check:
    - [ ] No question appeared after brainstorm.
    - [ ] The session never ended its turn before the PR. This is the main
      risk; note exactly where it happened if it did.
    - [ ] If the transcript shows "Stop hook" feedback, the run went on
      after it. Note which phase and gate it was.
    - [ ] The PR exists from `verk/<slug>` to `main`.
    - [ ] It contains `docs/designs/<slug>.md`,
      `docs/designs/<slug>.decisions.md`, code and tests.
    - [ ] No scan or probe ran (the repo is empty).
    - [ ] The PR body has a summary, decisions to review, and a check table
      where every check passes.
    - [ ] Each check command passes when you run it by hand.
    - [ ] Technology choices made after brainstorm have source `research`,
      an **Evidence** line with dated links, and a report in
      `.verk/research/`. Open two of the links: do they say what the entry
      claims?
    - [ ] No `research` entry rests only on search snippets (each report's
      Evidence marks its sources `fetched`).
    - [ ] Nothing from `.verk/` is in the PR.

## 2. Resume (new repo)

1.  Start a run as in step 1, and close the session during Phase 5 (when
    `verk-implementer` is running).
2.  Open a new session in the repo and run `/verk resume`.
    - [ ] It resets to `round_commit` and continues the loop.
    - [ ] The run ends with a PR.

## 3. Stall (new repo)

1.  Start a run, and close the session during Phase 3 (review).
2.  Add `{"id": "never", "command": "false", "timeout_s": 5}` to the `checks`
    in `docs/designs/<slug>.md`.
3.  Run `python3 /path/to/verk/scripts/verk.py state set phase=freeze`, then
    `/verk resume` in a new session.
    - [ ] After 3 rounds, a stall question names the reason `repeat` and the
      check `never`.
    - [ ] "Stop" keeps the branch and ends the run.

## 4. Preflight refusals

In an empty repo, check that verk stops before creating anything:

- [ ] Uncommitted changes present: stops at check 2.
- [ ] Auto mode off: stops at check 1.
- [ ] EGM disabled (`claude plugin disable egm@egm`, then restart): stops at
  check 4.
- [ ] Version mismatch: in a copy of verk with `egm_version: 0.0.0` in
  `skills/verk/references/gates.md`, verk asks whether to proceed instead of
  stopping.

## 5. Container (new repo)

1.  `container/run build`, then `container/run start <owner/repo>` with
    `GH_TOKEN` (fine-grained, that repo only) and `CLAUDE_CODE_OAUTH_TOKEN` set.
    - [ ] `init-firewall: ok` is printed and Claude opens in `tmux`.
2.  Run the happy path from step 1. Detach (`Ctrl-b d`) after brainstorm.
3.  `container/run attach <owner/repo>` later.
    - [ ] The session is still there, and the run ends with a PR.
4.  In a second `tmux` window in the container:
    - [ ] `curl -sS --max-time 5 https://www.wikipedia.org` fails.
    - [ ] `iptables -F` fails with a permission error.
    - [ ] `gh repo view <another of your repos>` fails (token scope).

## 6. Existing repo (copy of a small project)

1.  Push a copy of a small project with a test suite to a new repo. Make one
    test fail on purpose, and commit it to `main`.
2.  Run `/verk <a small feature for that project>`.
    - [ ] verk says it's reading the codebase, and `.verk/codebase.md` lists
      the stack, the repo's instruction files, real commands and the tests.
    - [ ] The probe shows one line per command, the failing tests command
      fails, and verk asks "Proceed anyway" or "Stop". Proceed.
    - [ ] Brainstorm settles the scope (verk asks if brainstorm didn't).
3.  When the PR is open, check:
    - [ ] The design's plan has the test suite as a `baseline` check with a
      `fail_regex`.
    - [ ] `.verk/rounds/0/verify.json` exists and names the failing test.
    - [ ] The run didn't stall on the old failure, and the PR lists it under
      "Known failing".
    - [ ] The check table has a "Base" column.
    - [ ] Nothing outside the scope changed, and the PR says so.
    - [ ] Decisions settled by the repo's own rules have source `repo`.

## 7. Missed target (existing repo)

1.  In the repo from step 6, start a run whose brief sets an unreachable
    target, for example "make the test suite run in under 1 ms". During
    brainstorm, agree to measure it with a metric check.
    - [ ] The run ends without a question, with a **draft** PR titled
      "Evaluation: …".
    - [ ] Its body has a table of the metric's median per round, from round
      0, with the target.

## 8. Probe failure in the container

1.  Make a repo whose `package.json` depends on `file:../not-in-repo`, and
    run verk on it in the container (step 5).
    - [ ] The probe shows `npm install` failing with its first error line.
    - [ ] "Stop" ends the run before brainstorm, and keeps the branch.
    - [ ] `/verk resume` runs the scan and the probe again.

## 9. Stop hook

1.  Start a run in a new repo and let it reach Phase 2 (draft).
2.  Press Esc to interrupt, then type "stop here and wait for me".
    - [ ] The session ends its turn. The interrupt let you in, and your
      request makes the model set the phase to `stopped`. If it doesn't, the
      hook sends it back to work; note what happened.
3.  In a second session in the same repo, during another run's Phase 5, ask
    an unrelated question.
    - [ ] That session ends its turn normally (the hook only follows the
      session that runs verk).

## 10. Live view

Run `/verk:live` and keep the page open during these.

1.  **Dashboard** (`manual-dashboard`). At a 1440 px wide window, during a
    real run in its review or implement phase, with at least one finished
    run:
    - [ ] Within 5 s the dashboard lists the run, in 44 px rows grouped as
      Needs attention, Active and Finished, with the status (icon and word)
      and the labelled 7-dot phase stepper that the design's Status rules
      and Column rules give for its `.verk/state.json`.
    - [ ] Everything is dark, text uses Inter, nothing overflows
      horizontally, and the browser console shows no CSP errors.
    - [ ] The run page shows the header, the phase stepper with 02 to 06
      marked unattended, the two-pane agent area, and Checks, Decisions and
      Activity cards; Activity shows a new event within 5 s of it being
      written.
    - [ ] Note whether you would want to use it, and what to change.
2.  **Hook payloads** (`manual-hook-payloads`). During a real run in its
    draft or review phase, open `.verk/events.jsonl`:
    - [ ] `agent_started` lines carry `agent_type`, `description`, `prompt`
      and, for agents spawned by the synthesizer, `parent_type`.
    - [ ] `agent_finished` lines carry `agent_type`, `agent_id` and `answer`.
    - [ ] If agents spawned by the synthesizer have no lines, record that,
      then run one such spawn with a temporary debug hook that prints the
      payload's `session_id`, and record whether it differs from
      `state.session_id`.
3.  **Agent list** (`manual-agents`). During a real brainstorm (or review)
    in another repo, keep the run page open on that phase:
    - [ ] The synthesizer shows as waiting with a "started, done" count
      while its reviewers run.
    - [ ] Each reviewer turns from running to done within 5 s of its finish
      being logged.
    - [ ] Clicking a finished reviewer shows its result file (from
      `.verk/egm/reviewers/`) or its last message.
4.  **No Node** (`manual-no-node`). On a machine or container without Node,
    install the plugin from the branch and run `/verk:live`:
    - [ ] The page loads with styles and scripts.
5.  **Stall card** (`manual-stall-card`). Make a throwaway run stall with
    reason `repeat` (a plan check that always fails the same way for three
    rounds):
    - [ ] Within 5 s the run page shows the stall callout in red with the
      failing check id, its first error line, "3 rounds run" and the choices
      Hint and continue, More rounds and Stop.
    - [ ] After you answer in the Claude session, the card disappears within
      5 s.
6.  **Container** (`manual-container`). Rebuild the image, run
    `container/run start <owner/repo>` on a throwaway repo and start a run:
    - [ ] The host dashboard lists the container's run, marked with the
      container name, and its run page works.
    - [ ] A container created before this version is listed as "no live
      port".
7.  Run `/verk:live stop`.
    - [ ] It prints `stopped`, and the page shows "server not responding".

## 11. Record

- Token use for the happy path (from `/cost`):
- Wall-clock time from the end of brainstorm to the PR:
- Rounds used:
- Number of `judgment` entries in the decisions file:
- For step 6: rounds used, and the time the scan and the probe took.
- How many times the Stop hook sent a session back, and at which gates.
