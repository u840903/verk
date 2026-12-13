# Verification Plan format

Every design doc verk writes needs a `### Verification Plan` subsection with
exactly one fenced `json` block. `verk.py check-plan` validates it before the
doc is frozen, and `verk.py verify` runs it every round. A doc can't be
changed after freeze, so get it right while drafting.

## Format

```json
{"checks": [
  {"id": "tests", "command": "uv run pytest -q", "timeout_s": 300,
   "count_regex": "(\\d+) passed"},
  {"id": "cli-run", "command": "uv run csv2json tests/data/people.csv | grep -q '\"name\": \"Ada\"'",
   "timeout_s": 60}
]}
```

| Field | Required | Meaning |
| :--- | :--- | :--- |
| `id` | yes | Unique, matching `[a-z0-9-]+`. Used in fingerprints and in the PR. |
| `command` | yes | Run with `bash -c` from the repo root. Exit 0 means pass. |
| `timeout_s` | no | Positive integer, default 120. A timeout counts as a failure. |
| `count_regex` | no | Only for checks whose `id` starts with `tests`. A regex with one group that captures how many tests ran. The counts are summed across `tests` checks. |

## Rules

- At least one check's `id` starts with `tests` and runs the test suite.
- At least one check runs the program the way a user would: runs the CLI,
  imports the library and calls it, or starts the server and makes a
  request.
- The command handles its own working directory and output matching, for
  example `cd cli && ./run.sh x.csv | grep -q 'ok'`.
- A check that needs a server starts and stops it inside its own command,
  for example `./serve & pid=$!; sleep 1; curl -fs localhost:8000/health;
  rc=$?; kill $pid; exit $rc`.
- Commands may install packages, and need no other network access.
- Add a `count_regex` when the test runner prints a count. Without one, the
  "tests dropped" guard is skipped and the PR says so.

## Library example

```json
{"checks": [
  {"id": "tests", "command": "uv run pytest -q", "timeout_s": 300,
   "count_regex": "(\\d+) passed"},
  {"id": "import-call", "command": "uv run python -c 'import slugify_sv as s; assert s.slugify(\"Åsa Öberg\") == \"asa-oberg\"'",
   "timeout_s": 60}
]}
```

## Existing repos

In an existing repo the plan has more parts. `verk.py check-plan` refuses
`baseline`, `improve_pct` and `harness` in an empty repo, because there is no
base code to compare with.

```json
{"scope": ["packages/api/"],
 "checks": [
  {"id": "tests", "command": "cd packages/api && uv run pytest -q -rf", "timeout_s": 600,
   "baseline": true, "fail_regex": "^FAILED (\\S+)", "count_regex": "(\\d+) passed"},
  {"id": "build", "command": "cd packages/api && uv build", "timeout_s": 300, "baseline": true},
  {"id": "tests-cache", "command": "cd packages/api && uv run pytest -q tests/test_cache.py",
   "timeout_s": 120},
  {"id": "p95-latency", "command": "cd packages/api && uv run python bench/latency.py",
   "timeout_s": 300,
   "metric": {"regex": "p95_ms=([0-9.]+)", "goal": "lower", "improve_pct": 30, "runs": 5}},
  {"id": "prod-like-load", "manual": "On the staging box, run bench/latency.py --target staging; p95 should be under 40 ms."}
 ],
 "harness": ["packages/api/bench/"]}
```

| Field | Where | Meaning |
| :--- | :--- | :--- |
| `baseline` | check | `true` marks existing behavior that must keep working. Every existing-repo plan has at least one: the repo's own build or test command, from the probe. |
| `fail_regex` | baseline check | A regex with one group that captures the id of each failing test, matched line by line (`^` is a line start). With it, a test that already failed on the base branch doesn't block the run, and a new one does. |
| `metric` | check | Makes it a metric check. `regex`: one group capturing a number (the last match counts). `goal`: `lower` or `higher`. `runs`: 1 to 20, default 3; the median counts. Exactly one of `target` (a fixed value) or `improve_pct` (percent better than the baseline median, above 0 and below 100). |
| `manual` | check | Instead of `command`: what a person should do and what they should see. verk never runs it; the PR lists it as a task. No other fields but `id`. |
| `scope` | top level | Path prefixes the run may change. A change elsewhere fails the round. The design doc and decisions file are always allowed. |
| `harness` | top level | Paths of a measurement tool that doesn't exist yet. verk builds these first, takes the metric baseline with them, and then implements the rest. Needs at least one metric check. Changing these files later fails the round. |

### How checks are judged

- **Plain check:** exit 0.
- **Baseline check:** exit 0. Or it failed on the base branch too, and
  either it has no `fail_regex` (it's then "known failing" and listed first in
  the PR) or every failing test id it prints also failed on the base branch.
  A failure that prints no test id never counts as old.
- **Metric check:** every run exits 0 and prints a value, and the median
  meets the target. A missed target alone, over 3 rounds or at the round cap,
  ends the run with a draft "Evaluation" PR rather than a question.
- **Manual check:** never run.

### Rules for existing repos

- Make the repo's existing test suite a `baseline` check with a
  `fail_regex` for its runner, for example:
  - pytest (with `-rf`): `^FAILED (\S+)`;
  - Jest and Vitest: `^\s*(?:FAIL|×)\s+(.+?)\s*$`;
  - Go: `^--- FAIL: (\S+)`;
  - Cargo: `^test (\S+) \.\.\. FAILED`.

  Check the runner's real output in the probe's `.verk/probe/verify.json`
  and adjust it.
- If the repo has no tests, the build is the baseline check, and the new
  feature's tests go in a new `tests-...` check.
- A check that needs a display, a GPU in a headed browser, a device, real
  hardware or a person is a manual check. Don't fake it with a headless
  check that can't measure the same thing. A headless proxy is fine as a
  metric check, as long as the manual check stays for the real thing.
- Measure before optimizing. If the metric needs a tool that doesn't exist,
  list it in `harness`, so the baseline is taken on the unoptimized code.
- Set `scope` whenever the brief limits the work to part of the repo, or a
  repo instruction does (for example "work only inside the named package").
