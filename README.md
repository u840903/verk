**verk** [værk] *noun* (Swedish): 1. a work, as of art or writing. 2. works; a mill or plant. 3. a public agency.

<hr />

Claude Code plugin that takes an EGM brainstorm to a pull request with passing checks

You answer the questions of [EGM](https://github.com/google/elephant-goldfish-model)'s brainstorm. verk then drafts the design, has EGM's reviewers check it, builds it on a new branch, and keeps fixing until the design's checks pass. It opens a pull request that lists every decision it made without you. It comes back to you only if it gets stuck.

- **Every choice is logged.** Each gate verk answers for you goes into a decisions file next to the design, with the options, the choice and its source, and the PR lists the judgment calls first ([format](skills/verk/references/decisions.md)).
- **A script decides when it's done.** The design doc's checks are shell commands; `verk.py` runs them and counts repeated failures, so pass, fail and stall don't depend on the model ([tests](tests/test_verk.py)).
- **Existing code keeps working.** In an existing repo, verk runs the checks on the base branch first. A check that passed there must still pass, and only new test failures block the run ([tests](tests/test_verk.py)).

## Install

```sh
claude plugin marketplace add u840903/verk
claude plugin install verk@verk
```

verk needs:

- Claude Code 2.1.271 or later
- [EGM](https://github.com/google/elephant-goldfish-model) 0.2.0, installed and enabled (`claude plugin install egm@egm`)
- the GitHub CLI, logged in (`gh auth login`)
- auto mode turned on in the session (Shift+Tab), or verk's [container](#running-in-a-container)

Restart Claude Code after updating EGM, so EGM's reviewer agents match the installed version.

## Usage

In a clone of a GitHub repo, empty or with existing code:

```text
/verk a CLI that converts CSV files to JSON
```

1. **Preflight.** verk checks auto mode, a clean tree, `gh`, and EGM. In a repo with no commits, it asks once whether it may push an empty initial commit to `main`.
2. **Existing code only: scan and probe.** verk reads the codebase into a summary that every later step gets, then runs the repo's own install, build and test commands on the base branch. If one fails, it asks whether to go on or stop and fix the environment.
3. **Brainstorm.** EGM asks you about the problem and scope, and writes a brief. In an existing repo it also settles which paths may change, and any measured target, such as a speed budget. Confirm the brief.
4. **Unattended.** verk drafts `docs/designs/<slug>.md`, runs EGM's review and applies one round of fixes, then implements the design on `verk/<slug>`, one round at a time, until every check passes. In an existing repo it first records which checks pass on the base code and measures any target there.
5. **Pull request.** You come back to a PR with the design, its decisions file (`docs/designs/<slug>.decisions.md`), the code and the tests. In an existing repo the check table shows the base branch next to the result.

When verk has to choose a library, framework, language, service or version for you, it doesn't answer from memory. A read-only research agent checks what is current on the web, opening release pages and docs, not just search results. verk then decides, and the decisions file lists the dated sources for each choice so you can check them in the PR.

Checks verk can't run, such as frame pacing on a real display, are listed in the PR as tasks for you. If the only thing left is a measured target verk couldn't reach, it opens a draft PR titled "Evaluation: …" with the numbers per round instead of asking you; close it if the change isn't worth it.

A Stop hook keeps the session working through the unattended part: if Claude tries to end its turn before the PR or a stall question, the hook sends it back. It only acts on the session running verk. To take over, press Esc and tell Claude to stop the run.

If it stalls (the same failures 3 rounds in a row, 10 rounds used, a command refused, or an EGM step failing), it asks you one question: give a hint, allow more rounds, retry, or stop. If you closed the session, open a new one in the repo and run:

```text
/verk resume
```

### Live view

To watch your runs, type this in any Claude session:

```text
/verk:live
```

It starts a small server in the background and prints `http://127.0.0.1:7319`. The page lists every verk run on this machine: active runs first, then runs finished in the last 72 hours. Each shows its status (`running`, `with_you`, `stalled`, `silent`, `done`, `stopped` or `missing`) and when it last did something. Click a run to see its seven phases from preflight to PR, the stall question and its choices if it is stuck, the decisions it made without you, the checks at the baseline and in the latest round, and a ticker of phase changes, checks, stalls and subagents, with why each subagent was started and what it answered. The page updates every 2 seconds.

The page is read-only and listens on 127.0.0.1 only; stall questions are still answered in the Claude session. Runs in verk's [container](#running-in-a-container) appear on the same dashboard. Stop the server with `/verk:live stop`. If port 7319 is taken, run `python3 scripts/verk.py live --port <n>` from the plugin folder.

To feed the page, verk keeps a run index in `~/.verk/runs/` and an event log in `.verk/events.jsonl`. Two hooks, on agent spawns (`PreToolUse` for the `Agent` tool) and on `SubagentStop`, log each subagent's type, task description, the first 600 characters of its prompt and the first 800 of its answer, with tokens and keys masked. They exit at once in sessions that aren't running verk. No hook runs on other tool calls.

### Conventions

If the [bruk](https://github.com/u840903/bruk) plugin is installed and has its `conventions` skill, verk reads it when it has to choose something the brief doesn't settle. Without it, those choices are logged as judgment calls.

### Running in a container

verk runs model-written code without asking you. To keep that code away from your files, run verk in its container ([Docker](https://www.docker.com/) or [OrbStack](https://orbstack.dev/)). The repo is cloned inside the container, Claude runs as a user without `sudo`, and outbound traffic is limited to GitHub, Anthropic, npm and PyPI. Because of that, Claude runs in bypass mode there, so no command waits for a prompt.

You need two tokens in your shell:

- `GH_TOKEN`: a [fine-grained token](https://github.com/settings/personal-access-tokens/new) for the target repo only, with read and write access to Contents and Pull requests. Code in the container can read it, so don't use a token that reaches your other repos.
- `CLAUDE_CODE_OAUTH_TOKEN`: from `claude setup-token`.

From a clone of verk:

```sh
container/run build
container/run start u840903/my-repo
```

You land in Claude inside `tmux`. `start` also publishes the container's live view on your Mac's loopback, so its run shows up in `/verk:live` on the host (containers created before verk 0.5.0 are listed as "no live port"; recreate them to get one). Run `/verk <prompt>` and answer brainstorm. Detach with `Ctrl-b d` and walk away. Come back with `container/run attach u840903/my-repo`, and delete the container with `container/run rm u840903/my-repo` once the PR is open.

To allow more domains (another package registry, say), set `VERK_ALLOW_DOMAINS="example.org other.example"` before `start`. The image is Linux, so builds that need macOS won't work. Web search works there, but fetching pages is limited to the allowlist, so research is thinner; add documentation sites to `VERK_ALLOW_DOMAINS` if it matters. Neither will a repo that depends on files outside its own checkout (such as `file:../other` in `package.json`), or checks that need a GPU or a display; preflight shows this before you leave.

### Undoing a run

Close the PR, delete the remote and local `verk/<slug>` branch, and delete `.verk/`. An initial commit pushed to `main` stays.

### Limits

- Tests that already fail on the base branch are reported, not fixed. Without a way to tell which tests fail (a `fail_regex` in the plan), a suite that already fails can't catch new breakage; the PR lists it first.
- Checks that need real hardware or a person aren't run; the PR lists them for you.
- One review round on the design; the design is frozen before any code is written.
- The model writes both the code and the tests. Read the tests in the PR.

## Development

```sh
python3 -m unittest discover -s tests
python3 -m py_compile scripts/verk.py scripts/verk_live.py
claude plugin validate .claude-plugin/plugin.json
container/run build
```

Load a checkout with `claude --plugin-dir .`.

The live view page is a React app in `web/` (Vite, Tailwind CSS, shadcn/ui). Its built output in `scripts/live/` is committed, so users never need Node. After changing anything in `web/`, rebuild with Node 22 or later and commit the source and the output together:

```sh
cd web && npm ci && npm run build
```

The build also writes `scripts/live/build.json`, a hash of the source; a test fails if the source changed after the last build. For a dev server with hot reload, run `python3 scripts/verk.py live` and `npm run dev` in `web/` side by side (the dev server proxies `/api`). Two branches that both rebuild always conflict in `scripts/live/`: after merging, rebuild and commit the output. Add shadcn components with `npx shadcn@latest add <name>` in `web/`. Before a release, run the [manual end-to-end test](tests/MANUAL.md). The design is in [docs/designs/verk.md](docs/designs/verk.md). Report problems in [issues](https://github.com/u840903/verk/issues).

## License

MIT. See [LICENSE](LICENSE).
