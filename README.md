**verk** [værk] *noun* (Swedish): 1. a work, as of art or writing. 2. works; a mill or plant. 3. a public agency.

<hr />

Claude Code plugin that takes an EGM brainstorm to a pull request with passing checks

You answer the questions of [EGM](https://github.com/google/elephant-goldfish-model)'s brainstorm. verk then drafts the design, has EGM's reviewers check it, builds it on a new branch, and keeps fixing until the design's checks pass. It opens a pull request that lists every decision it made without you. It comes back to you only if it gets stuck.

- **Every choice is logged.** Each gate verk answers for you goes into `DECISIONS.md` with the options, the choice and its source, and the PR lists the judgment calls first ([format](skills/verk/references/decisions.md)).
- **A script decides when it's done.** The design doc's checks are shell commands; `verk.py` runs them and counts repeated failures, so pass, fail and stall don't depend on the model ([tests](tests/test_verk.py)).

## Install

```sh
claude plugin marketplace add u840903/verk
claude plugin install verk@verk
```

verk needs:

- Claude Code 2.1.271 or later
- [EGM](https://github.com/google/elephant-goldfish-model) 0.2.0, installed and enabled (`claude plugin install egm@egm`)
- the GitHub CLI, logged in (`gh auth login`)
- auto mode turned on in the session (Shift+Tab)

Restart Claude Code after updating EGM, so EGM's reviewer agents match the installed version.

## Usage

In a clone of an empty or near-empty GitHub repo (a README, a license, `.gitignore` and `.github/` are fine):

```text
/verk a CLI that converts CSV files to JSON
```

1. **Preflight.** verk checks auto mode, a clean tree, `gh`, and EGM. In a repo with no commits, it asks once whether it may push an empty initial commit to `main`.
2. **Brainstorm.** EGM asks you about the problem and scope, and writes a brief. Confirm it.
3. **Unattended.** verk drafts `docs/designs/<slug>.md`, runs EGM's review and applies one round of fixes, then implements the design on `verk/<slug>`, one round at a time, until every check passes.
4. **Pull request.** You come back to a PR with the design, `DECISIONS.md`, the code and the tests.

If it stalls (the same failures 3 rounds in a row, 10 rounds used, a command refused, or an EGM step failing), it asks you one question: give a hint, allow more rounds, retry, or stop. If you closed the session, open a new one in the repo and run:

```text
/verk resume
```

### Conventions

If the [bruk](https://github.com/u840903/bruk) plugin is installed and has its `conventions` skill, verk reads it when it has to choose something the brief doesn't settle. Without it, those choices are logged as judgment calls.

### Undoing a run

Close the PR, delete the remote and local `verk/<slug>` branch, and delete `.verk/`. An initial commit pushed to `main` stays.

### Limits

- Empty or near-empty repos only.
- One review round on the design; the design is frozen before any code is written.
- The model writes both the code and the tests. Read the tests in the PR.

## Development

```sh
python3 -m unittest discover -s tests
python3 -m py_compile scripts/verk.py
claude plugin validate .claude-plugin/plugin.json
```

Load a checkout with `claude --plugin-dir .`. Before a release, run the [manual end-to-end test](tests/MANUAL.md). The design is in [docs/designs/verk.md](docs/designs/verk.md). Report problems in [issues](https://github.com/u840903/verk/issues).

## License

MIT. See [LICENSE](LICENSE).
