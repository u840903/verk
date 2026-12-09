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
