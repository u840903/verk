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
    - [ ] The PR exists from `verk/<slug>` to `main`.
    - [ ] It contains `docs/designs/<slug>.md`, `DECISIONS.md`, code and tests.
    - [ ] The PR body has a summary, decisions to review, and a check table
      where every check passes.
    - [ ] Each check command passes when you run it by hand.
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

In a near-empty repo, check that verk stops before creating anything:

- [ ] Uncommitted changes present: stops at check 2.
- [ ] Auto mode off: stops at check 1.
- [ ] EGM disabled (`claude plugin disable egm@egm`, then restart): stops at
  check 4.
- [ ] A `main.py` committed: stops at check 3.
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

## 6. Record

- Token use for the happy path (from `/cost`):
- Wall-clock time from the end of brainstorm to the PR:
- Rounds used:
- Number of `judgment` entries in `DECISIONS.md`:
