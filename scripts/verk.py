#!/usr/bin/env python3
"""verk helper: plugin lookup, state, verification and stall detection.

Run from the target repo:  python3 verk.py <command> [args]
Standard library only. Every command prints JSON or one word and exits
non-zero on error.
"""
from __future__ import annotations

import argparse
import fnmatch
import json
import os
import re
import statistics
import subprocess
import sys
import tempfile
from pathlib import Path

STATE_PATH = Path(".verk/state.json")
STATE_VERSION = 2
PHASES = ("preflight", "brainstorm", "draft", "review", "freeze",
          "implement", "pr", "done", "stopped")
KINDS = ("empty", "existing")
MODES = ("harness", "build")
ROOT_ALLOW = ("README*", "LICENSE*", ".gitignore", ".gitattributes", ".editorconfig")
ID_RE = re.compile(r"^[a-z0-9-]+$")
PATH_RE = re.compile(r"(?<![\w.])/[^\s:'\"]+")
HEX_RE = re.compile(r"\b[0-9a-f]{7,}\b", re.IGNORECASE)
DIGIT_RE = re.compile(r"\d+")
ERROR_RE = re.compile(r"error|fail|assert", re.IGNORECASE)
TAIL_LINES = 40
DEFAULT_TIMEOUT = 120
DEFAULT_RUNS = 3
MAX_RUNS = 20
REPEAT_LIMIT = 3
METRIC_MISS = "metric-miss:"
# Phases in which nobody is watching: the turn must not end without a PR or
# a stall question.
UNATTENDED_PHASES = ("draft", "review", "freeze", "implement", "pr")
PLUGIN_ROOT = Path(__file__).resolve().parent.parent
STOP_REASON = (
    "A verk run is in progress in this repo (phase: {phase}) and nobody is "
    "watching. Don't end the turn and don't wait for the user. Answer any EGM "
    "gate yourself as {gates} says, log the choice in {decisions}, and "
    "continue with the step for phase '{phase}' in {skill}. If the run is "
    "truly stuck, record it with `python3 {script} state set-stall <reason> "
    "\"<detail>\"` and ask the stall question with AskUserQuestion. Only if "
    "the user explicitly asked you in this conversation to stop the run, run "
    "`python3 {script} state set phase=stopped`."
)

# Defaults for keys added in state version 2, so a v0.1.0 run can resume.
V1_DEFAULTS = {
    "kind": "empty",
    "decisions_file": "DECISIONS.md",
    "mode": "build",
    "baseline": None,
    "harness_commit": None,
    "session_id": None,
}


class VerkError(Exception):
    """An error reported to the caller with a non-zero exit."""

    def __init__(self, message: str, code: int = 1):
        super().__init__(message)
        self.code = code


# ---------------------------------------------------------------- helpers

def git(*args: str, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], capture_output=True, text=True, check=check)


def repo_root() -> Path:
    proc = git("rev-parse", "--show-toplevel", check=False)
    if proc.returncode != 0:
        raise VerkError("not inside a git repository")
    return Path(proc.stdout.strip())


def head() -> str:
    proc = git("rev-parse", "HEAD", check=False)
    if proc.returncode != 0:
        raise VerkError("repository has no commits")
    return proc.stdout.strip()


def emit(value) -> None:
    if isinstance(value, str):
        print(value)
    else:
        print(json.dumps(value, indent=2, sort_keys=True))


def load_state() -> dict:
    if not STATE_PATH.exists():
        raise VerkError("no verk state in this repository (.verk/state.json)", 3)
    state = json.loads(STATE_PATH.read_text())
    for key, value in V1_DEFAULTS.items():
        state.setdefault(key, value)
    return state


def save_state(state: dict) -> None:
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=STATE_PATH.parent, prefix=".state-", suffix=".json")
    with os.fdopen(fd, "w") as fh:
        json.dump(state, fh, indent=2, sort_keys=True)
        fh.write("\n")
    os.replace(tmp, STATE_PATH)


def is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


# ---------------------------------------------------------------- locate

def registry_path() -> Path:
    override = os.environ.get("VERK_PLUGINS_FILE")
    if override:
        return Path(override)
    return Path.home() / ".claude" / "plugins" / "installed_plugins.json"


def cmd_locate(args) -> None:
    path = registry_path()
    if not path.exists():
        raise VerkError(f"plugin registry not found: {path}", 2)
    plugins = json.loads(path.read_text()).get("plugins", {})
    keys = [k for k in plugins if k.startswith(args.name + "@")]
    exact = f"{args.name}@{args.name}"
    keys.sort(key=lambda k: (k != exact, k))
    try:
        top = str(repo_root())
    except VerkError:
        top = None
    for key in keys:
        entries = plugins[key] or []
        local = [e for e in entries
                 if e.get("scope") in ("project", "local")
                 and top is not None
                 and os.path.realpath(e.get("projectPath", "")) == os.path.realpath(top)]
        user = [e for e in entries if e.get("scope") == "user"]
        for entry in local + user:
            emit({"root": entry["installPath"], "version": entry.get("version")})
            return
    raise VerkError(f"plugin '{args.name}' is not installed", 2)


# ---------------------------------------------------------------- repo-kind

def allowed(path: str) -> bool:
    if path.startswith(".github/"):
        return True
    return "/" not in path and any(fnmatch.fnmatchcase(path, pat) for pat in ROOT_ALLOW)


def cmd_repo_kind(args) -> None:
    files = [f for f in git("ls-files").stdout.splitlines() if f]
    emit("existing" if any(not allowed(f) for f in files) else "empty")


# ---------------------------------------------------------------- slug

def branch_exists(name: str) -> bool:
    if git("rev-parse", "--verify", "--quiet", f"refs/heads/{name}", check=False).returncode == 0:
        return True
    remote = git("ls-remote", "--heads", "origin", name, check=False)
    return remote.returncode == 0 and bool(remote.stdout.strip())


def make_slug(text: str) -> str:
    ascii_text = text.encode("ascii", "ignore").decode().lower()
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_text).strip("-") or "feature"
    if len(slug) > 40:
        cut = slug[:41]
        slug = cut[:cut.rfind("-")] if "-" in cut else slug[:40]
        slug = slug.strip("-") or "feature"
    return slug


def cmd_slug(args) -> None:
    base = make_slug(args.text)
    slug, n = base, 2
    while branch_exists(f"verk/{slug}"):
        slug = f"{base}-{n}"
        n += 1
    emit(slug)


# ---------------------------------------------------------------- state

def cmd_state(args) -> None:
    action = args.action
    if action == "init":
        state = {
            "version": STATE_VERSION,
            "phase": "preflight",
            "slug": args.slug,
            "kind": args.kind,
            "branch": f"verk/{args.slug}",
            "base_branch": args.base_branch,
            "egm": {"root": args.egm_root, "version": args.egm_version},
            "conventions": args.conventions,
            "design_doc": f"docs/designs/{args.slug}.md",
            "decisions_file": f"docs/designs/{args.slug}.decisions.md",
            "freeze_commit": None,
            "round_commit": None,
            "mode": "build",
            "baseline": None,
            "harness_commit": None,
            "session_id": None,
            "round": 1,
            "round_cap": 10,
            "repeat_count": 0,
            "last_fingerprints": [],
            "test_count": None,
            "stall": None,
            "hints": [],
        }
        save_state(state)
        emit(state)
        return

    state = load_state()
    if action == "get":
        emit(state if args.key is None else state.get(args.key))
        return
    if action == "set":
        key, _, value = args.assignment.partition("=")
        if key != "phase" or value not in PHASES:
            raise VerkError(f"only phase=<{'|'.join(PHASES)}> can be set")
        state["phase"] = value
    elif action == "set-freeze":
        state["freeze_commit"] = state["round_commit"] = head()
        try:
            harness = extract_plan(doc_path(state)).get("harness")
        except VerkError:
            harness = None  # check-plan runs before freeze; a missing plan has no harness
        state["mode"] = "harness" if harness else "build"
    elif action == "set-session":
        session = args.session_id
        if not session or session.startswith("${"):  # placeholder left unsubstituted
            session = os.environ.get("CLAUDE_CODE_SESSION_ID")
        if not session:
            raise VerkError("no session id: pass one, or run inside Claude Code")
        state["session_id"] = session
    elif action == "set-stall":
        state["stall"] = {"reason": args.reason, "detail": args.detail}
    elif action == "answer-stall":
        choice = args.choice
        if choice == "hint":
            if not args.text:
                raise VerkError("answer-stall hint needs the hint text")
            state["hints"].append(args.text)
            state["repeat_count"] = 0
            state["stall"] = None
        elif choice == "more":
            state["round_cap"] += 5
            state["repeat_count"] = 0
            state["stall"] = None
        elif choice == "retry":
            state["stall"] = None
        elif choice == "stop":
            state["phase"] = "stopped"
    save_state(state)
    emit(state)


# ---------------------------------------------------------------- plan

def extract_plan(doc: Path) -> dict:
    """Return the parsed JSON block that follows '### Verification Plan'."""
    if not doc.exists():
        raise VerkError(f"design doc not found: {doc}")
    text = doc.read_text()
    marker = re.search(r"^###\s+Verification Plan\s*$", text, re.MULTILINE)
    if not marker:
        raise VerkError("no '### Verification Plan' heading")
    block = re.search(r"^\s*```json\s*\n(.*?)^\s*```", text[marker.end():],
                      re.MULTILINE | re.DOTALL)
    if not block:
        raise VerkError("no ```json block after '### Verification Plan'")
    try:
        return json.loads(block.group(1))
    except json.JSONDecodeError as exc:
        raise VerkError(f"Verification Plan is not valid JSON: {exc}")


def load_plan_file(path: Path) -> dict:
    if not path.exists():
        raise VerkError(f"plan file not found: {path}")
    try:
        return json.loads(path.read_text())
    except json.JSONDecodeError as exc:
        raise VerkError(f"plan file is not valid JSON: {exc}")


def one_group_regex(value) -> bool:
    try:
        return re.compile(value).groups == 1
    except (re.error, TypeError):
        return False


def path_list_errors(name: str, value) -> list:
    if not isinstance(value, list) or not value:
        return [f"'{name}' must be a non-empty list of paths"]
    errors = []
    for item in value:
        if (not isinstance(item, str) or not item.strip() or item.startswith("/")
                or ".." in Path(item).parts):
            errors.append(f"'{name}': {item!r} must be a relative path without '..'")
    return errors


def metric_errors(where: str, metric) -> list:
    if not isinstance(metric, dict):
        return [f"{where}: metric must be an object"]
    errors = []
    if not one_group_regex(metric.get("regex")):
        errors.append(f"{where}: metric.regex must compile and have exactly one group")
    if metric.get("goal") not in ("lower", "higher"):
        errors.append(f"{where}: metric.goal must be 'lower' or 'higher'")
    runs = metric.get("runs")
    if runs is not None and (not isinstance(runs, int) or isinstance(runs, bool)
                             or not 1 <= runs <= MAX_RUNS):
        errors.append(f"{where}: metric.runs must be an integer from 1 to {MAX_RUNS}")
    has_target, has_pct = "target" in metric, "improve_pct" in metric
    if has_target == has_pct:
        errors.append(f"{where}: metric needs exactly one of 'target' and 'improve_pct'")
    elif has_target and not is_number(metric["target"]):
        errors.append(f"{where}: metric.target must be a number")
    elif has_pct and not (is_number(metric["improve_pct"]) and 0 < metric["improve_pct"] < 100):
        errors.append(f"{where}: metric.improve_pct must be a number above 0 and below 100")
    return errors


def plan_errors(plan, kind: str = "empty", probe: bool = False) -> list:
    """Rule violations in a plan. A probe plan skips the rules about what a
    design's plan must contain (a tests check, baseline checks by kind)."""
    errors = []
    checks = plan.get("checks") if isinstance(plan, dict) else None
    if not isinstance(checks, list) or not checks:
        return ["'checks' must be a non-empty list"]
    seen = set()
    for i, check in enumerate(checks):
        where = f"check {i + 1}"
        if not isinstance(check, dict):
            errors.append(f"{where}: must be an object")
            continue
        cid = check.get("id")
        if not isinstance(cid, str) or not ID_RE.match(cid):
            errors.append(f"{where}: id must match [a-z0-9-]+")
            cid = ""
        elif cid in seen:
            errors.append(f"{where}: duplicate id '{cid}'")
        else:
            seen.add(cid)
            where = f"check '{cid}'"
        has_cmd = isinstance(check.get("command"), str) and bool(check["command"].strip())
        has_manual = isinstance(check.get("manual"), str) and bool(check["manual"].strip())
        if "command" in check and "manual" in check:
            errors.append(f"{where}: has both 'command' and 'manual'")
        elif not (has_cmd or has_manual):
            errors.append(f"{where}: needs a non-empty 'command' or 'manual'")
        if has_manual and not has_cmd:
            for key in ("baseline", "metric", "count_regex", "fail_regex"):
                if key in check:
                    errors.append(f"{where}: a manual check can't have '{key}'")
            if cid.startswith("tests"):
                errors.append(f"{where}: a manual check's id can't start with 'tests'")
        timeout = check.get("timeout_s")
        if timeout is not None and (not isinstance(timeout, int) or isinstance(timeout, bool) or timeout <= 0):
            errors.append(f"{where}: timeout_s must be a positive integer")
        if "count_regex" in check and not one_group_regex(check["count_regex"]):
            errors.append(f"{where}: count_regex must compile and have exactly one group")
        if "baseline" in check and not isinstance(check["baseline"], bool):
            errors.append(f"{where}: baseline must be true or false")
        if "fail_regex" in check:
            if check.get("baseline") is not True:
                errors.append(f"{where}: fail_regex is only allowed on baseline checks")
            elif not one_group_regex(check["fail_regex"]):
                errors.append(f"{where}: fail_regex must compile and have exactly one group")
        if "metric" in check:
            errors.extend(metric_errors(where, check["metric"]))
    if probe:
        return errors
    if not any(isinstance(c, dict) and str(c.get("id", "")).startswith("tests")
               and isinstance(c.get("command"), str) for c in checks):
        errors.append("at least one check id must start with 'tests'")
    if "scope" in plan:
        errors.extend(path_list_errors("scope", plan["scope"]))
    metrics = [c for c in checks if isinstance(c, dict) and "metric" in c]
    if "harness" in plan:
        errors.extend(path_list_errors("harness", plan["harness"]))
        if not metrics:
            errors.append("'harness' needs at least one metric check")
    baselines = [c for c in checks if isinstance(c, dict) and c.get("baseline") is True]
    if kind == "existing" and not baselines:
        errors.append("an existing repo's plan needs at least one check with \"baseline\": true")
    if kind == "empty":
        if baselines:
            errors.append("'baseline' checks need an existing repo")
        if any(isinstance(c.get("metric"), dict) and "improve_pct" in c["metric"] for c in metrics):
            errors.append("'improve_pct' needs an existing repo; use 'target'")
        if "harness" in plan:
            errors.append("'harness' needs an existing repo")
    return errors


def doc_path(state: dict) -> Path:
    return repo_root() / state["design_doc"]


def cmd_check_plan(args) -> None:
    state = None
    if STATE_PATH.exists():
        state = load_state()
    kind = args.kind or (state["kind"] if state else "empty")
    if args.doc:
        doc = Path(args.doc)
    elif state:
        doc = doc_path(state)
    else:
        raise VerkError("no design doc given and no verk state", 3)
    errors = plan_errors(extract_plan(doc), kind)
    if errors:
        emit({"errors": errors})
        raise SystemExit(1)
    emit("ok")


# ---------------------------------------------------------------- verify

def tail(text: str) -> str:
    return "\n".join(text.splitlines()[-TAIL_LINES:])


def first_error_line(stdout: str, stderr: str, exit_code: int, timed_out: bool) -> str:
    for line in stderr.splitlines():
        if line.strip():
            return line.strip()
    for line in stdout.splitlines():
        if ERROR_RE.search(line):
            return line.strip()
    return "timeout" if timed_out else f"exit {exit_code}"


def run_command(command: str, cwd: Path, timeout: int) -> dict:
    try:
        proc = subprocess.run(["bash", "-c", command], cwd=cwd,
                              capture_output=True, text=True, timeout=timeout)
        out, err, code, timed_out = proc.stdout, proc.stderr, proc.returncode, False
    except subprocess.TimeoutExpired as exc:
        out = exc.stdout.decode() if isinstance(exc.stdout, bytes) else (exc.stdout or "")
        err = exc.stderr.decode() if isinstance(exc.stderr, bytes) else (exc.stderr or "")
        code, timed_out = -1, True
    return {"out": out, "err": err, "code": code, "timed_out": timed_out}


def result_from_run(check: dict, run: dict) -> dict:
    code = run["code"]
    return {
        "id": check["id"],
        "passed": code == 0,
        "exit_code": code,
        "stdout_tail": tail(run["out"]),
        "stderr_tail": tail(run["err"]),
        "first_error_line": "" if code == 0 else
        first_error_line(run["out"], run["err"], code, run["timed_out"]),
    }


def check_kind(check: dict) -> str:
    if "manual" in check and "command" not in check:
        return "manual"
    if "metric" in check:
        return "metric"
    if check.get("baseline") is True:
        return "baseline"
    return "plain"


def metric_target(metric: dict, baseline_value):
    """The value the median must meet, or None if it can't be computed."""
    if "target" in metric:
        return float(metric["target"])
    if baseline_value is None:
        return None
    factor = metric["improve_pct"] / 100.0
    if metric["goal"] == "lower":
        return baseline_value * (1 - factor)
    return baseline_value * (1 + factor)


def meets(metric: dict, median: float, target: float) -> bool:
    return median <= target if metric["goal"] == "lower" else median >= target


def run_metric(check: dict, cwd: Path, timeout: int, mode: str, baseline_value) -> dict:
    metric = check["metric"]
    regex = re.compile(metric["regex"], re.MULTILINE)
    values, last_run, problem = [], None, None
    for _ in range(metric.get("runs") or DEFAULT_RUNS):
        run = run_command(check["command"], cwd, timeout)
        last_run = run
        if run["code"] != 0:
            problem = run
            break
        found = regex.findall(run["out"] + "\n" + run["err"])
        try:
            values.append(float(found[-1]))
        except (IndexError, ValueError):
            problem = dict(run, code=1, err=f"no metric value matched /{metric['regex']}/\n" + run["err"])
            break
    result = result_from_run(check, problem or last_run)
    result.update({"values": values, "median": None, "target_value": None,
                   "baseline_median": baseline_value, "metric_miss": False})
    if problem:
        result["passed"] = False
        result["first_error_line"] = first_error_line(
            problem["out"], problem["err"], problem["code"], problem["timed_out"])
        return result
    median = statistics.median(values)
    target = metric_target(metric, baseline_value)
    result.update({"median": median, "target_value": target})
    if mode in ("harness", "probe", "baseline"):
        # Only whether a value can be measured matters here.
        result["passed"] = True
        return result
    if target is None:
        result.update({"passed": False, "first_error_line": "no baseline value for improve_pct"})
        return result
    result["passed"] = meets(metric, median, target)
    if not result["passed"]:
        result["metric_miss"] = True
        result["first_error_line"] = f"median {median:g} misses target {target:g} ({metric['goal']} is better)"
    return result


def judge_baseline(check: dict, result: dict, run: dict, base) -> None:
    """Apply 'no new failures' to a baseline check that ran after round 0."""
    regex = check.get("fail_regex")
    failed = sorted(set(re.findall(regex, run["out"] + "\n" + run["err"], re.MULTILINE))) if regex else []
    result["failed_ids"] = failed if regex else None
    result["new_failed_ids"] = []
    if result["passed"]:
        return
    if not base:
        result["first_error_line"] = "baseline check has no round-0 result"
        return
    if base["passed"]:
        return  # it worked on the base branch, so any failure is new
    if base.get("failed_ids") is None:
        result["passed"] = True
        result["known_failing"] = True
        return
    if not failed:
        # Failing without a recognisable test id: can't show it's an old failure.
        return
    new = sorted(set(failed) - set(base["failed_ids"]))
    result["new_failed_ids"] = new
    if new:
        result["first_error_line"] = "new failures: " + ", ".join(new)
    else:
        result["passed"] = True


def run_check(check: dict, cwd: Path, mode: str, state) -> tuple:
    """Run one check. Returns (result, count). mode is probe|baseline|harness|build."""
    kind = check_kind(check)
    if kind == "manual":
        return {"id": check["id"], "kind": "manual", "manual": True, "passed": True,
                "counted": False, "description": check["manual"]}, None
    timeout = check.get("timeout_s") or DEFAULT_TIMEOUT
    base = (state or {}).get("baseline") or {}
    if kind == "metric":
        result = run_metric(check, cwd, timeout, mode,
                            (base.get("metrics") or {}).get(check["id"]))
        run = None
    else:
        run = run_command(check["command"], cwd, timeout)
        result = result_from_run(check, run)
    result["kind"] = kind
    result["counted"] = not (mode == "harness" and kind == "plain")
    if kind == "baseline" and run is not None:
        if mode in ("harness", "build"):
            judge_baseline(check, result, run, (base.get("checks") or {}).get(check["id"]))
        elif check.get("fail_regex"):
            found = re.findall(check["fail_regex"], run["out"] + "\n" + run["err"], re.MULTILINE)
            result["failed_ids"] = sorted(set(found))
    count = None
    if check.get("count_regex") and check["id"].startswith("tests") and run is not None \
            and result["counted"]:
        matches = re.findall(check["count_regex"], run["out"] + "\n" + run["err"])
        if matches:
            count = sum(int(m) for m in matches if str(m).isdigit())
    return result, count


def in_paths(path: str, prefixes) -> bool:
    for prefix in prefixes:
        p = prefix.rstrip("/")
        if path == p or path.startswith(p + "/"):
            return True
    return False


def changed_paths(since: str) -> list:
    proc = git("diff", "--name-only", since, "HEAD", check=False)
    return [p for p in proc.stdout.splitlines() if p] if proc.returncode == 0 else []


def scope_report(plan: dict, state: dict) -> list:
    """Paths changed since freeze that the run may not change."""
    if not state.get("freeze_commit"):
        return []
    harness = plan.get("harness") or []
    if state.get("mode") == "harness":
        allowed_paths = harness
    elif plan.get("scope"):
        allowed_paths = list(plan["scope"]) + harness
    else:
        return []
    exempt = {state.get("decisions_file"), state.get("design_doc")}
    return [p for p in changed_paths(state["freeze_commit"])
            if p not in exempt and not in_paths(p, allowed_paths)]


def harness_report(plan: dict, state: dict) -> bool:
    if not state.get("harness_commit") or not plan.get("harness"):
        return False
    diff = git("diff", "--quiet", state["harness_commit"], "HEAD", "--", *plan["harness"], check=False)
    return diff.returncode != 0


def run_plan(plan: dict, root: Path, mode: str, state) -> tuple:
    checks, counts = [], []
    for check in plan["checks"]:
        result, count = run_check(check, root, mode, state)
        checks.append(result)
        if count is not None:
            counts.append(count)
    return checks, (sum(counts) if counts else None)


def cmd_verify(args) -> None:
    root = repo_root()
    if args.plan:
        plan = load_plan_file(Path(args.plan))
        errors = plan_errors(plan, probe=True)
        if errors:
            raise VerkError("invalid plan: " + "; ".join(errors))
        checks, count = run_plan(plan, root, "probe", None)
        report = {"round": "probe", "doc_unchanged": True, "test_count": count,
                  "out_of_scope": [], "harness_modified": False, "checks": checks}
        ok = all(c["passed"] for c in checks)
    else:
        state = load_state()
        plan = extract_plan(root / state["design_doc"])
        errors = plan_errors(plan, state["kind"])
        if errors:
            raise VerkError("invalid Verification Plan: " + "; ".join(errors))
        unchanged = True
        if state.get("freeze_commit"):
            diff = git("diff", "--quiet", state["freeze_commit"], "--", state["design_doc"], check=False)
            unchanged = diff.returncode == 0
        checks, count = run_plan(plan, root, state.get("mode") or "build", state)
        report = {
            "round": state["round"],
            "mode": state.get("mode") or "build",
            "doc_unchanged": unchanged,
            "test_count": count,
            "out_of_scope": scope_report(plan, state),
            "harness_modified": harness_report(plan, state),
            "checks": checks,
        }
        ok = (unchanged and not report["out_of_scope"] and not report["harness_modified"]
              and all(c["passed"] for c in checks if c.get("counted", True)))
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2) + "\n")
    emit("ok" if ok else "failed")


# ---------------------------------------------------------------- baseline

def cmd_baseline(args) -> None:
    state = load_state()
    if state["kind"] != "existing":
        emit("skipped")
        return
    if not state.get("freeze_commit"):
        raise VerkError("no freeze commit yet; run 'state set-freeze' first")
    if head() != state["freeze_commit"]:
        raise VerkError("HEAD is not the freeze commit; the baseline must measure the base code")
    root = repo_root()
    plan = extract_plan(root / state["design_doc"])
    checks, count = run_plan(plan, root, "baseline", state)
    report = {"round": 0, "mode": "baseline", "doc_unchanged": True, "test_count": count,
              "out_of_scope": [], "harness_modified": False, "checks": checks}
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2) + "\n")

    by_id = {c["id"]: c for c in plan["checks"]}
    baseline = {"checks": {}, "metrics": {}}
    for result in checks:
        check = by_id[result["id"]]
        kind = result["kind"]
        if kind == "baseline":
            failed_ids = result.get("failed_ids") or None
            baseline["checks"][result["id"]] = {
                "passed": result["passed"],
                # No captured ids means old and new failures can't be told apart.
                "failed_ids": None if result["passed"] else failed_ids,
            }
        elif kind == "metric":
            baseline["metrics"][result["id"]] = result.get("median")
    state["baseline"] = baseline
    if count is not None:
        state["test_count"] = count
    save_state(state)

    if not plan.get("harness"):
        missing = [c["id"] for c in plan["checks"]
                   if isinstance(c.get("metric"), dict) and "improve_pct" in c["metric"]
                   and baseline["metrics"].get(c["id"]) is None]
        if missing:
            raise VerkError("no baseline value for improve_pct metric(s) "
                            + ", ".join(missing) + " and the plan has no harness")
    emit(baseline)


# ---------------------------------------------------------------- stall

def normalize(line: str) -> str:
    line = PATH_RE.sub("<path>", line)
    line = HEX_RE.sub("<hex>", line)
    line = DIGIT_RE.sub("N", line)
    return " ".join(line.split())


def fingerprints(report: dict, previous_count) -> list:
    prints = []
    for c in report["checks"]:
        if c["passed"] or not c.get("counted", True):
            continue
        if c.get("metric_miss"):
            prints.append(METRIC_MISS + c["id"])
        else:
            prints.append(f"{c['id']}|{c['exit_code']}|{normalize(c.get('first_error_line', ''))}")
    if not report.get("doc_unchanged", True):
        prints.append("design-doc-modified")
    if report.get("out_of_scope"):
        prints.append("out-of-scope")
    if report.get("harness_modified"):
        prints.append("harness-modified")
    count = report.get("test_count")
    if count == 0:
        prints.append("no-tests")
    elif count is not None and previous_count is not None and count < previous_count:
        prints.append("tests-dropped")
    return sorted(set(prints))


def finish_harness(state: dict, report: dict) -> None:
    baseline = state.get("baseline") or {"checks": {}, "metrics": {}}
    metrics = baseline.setdefault("metrics", {})
    for c in report["checks"]:
        if c.get("kind") == "metric":
            metrics[c["id"]] = c.get("median")
    state["baseline"] = baseline
    state["harness_commit"] = head()
    state["mode"] = "build"
    state["repeat_count"] = 0


def cmd_stall(args) -> None:
    state = load_state()
    report = json.loads(Path(args.report).read_text())
    prints = fingerprints(report, state.get("test_count"))
    if not prints:
        if state.get("mode") == "harness":
            finish_harness(state, report)
            outcome = "continue"
        else:
            outcome = "pass"
    else:
        if prints == state.get("last_fingerprints"):
            state["repeat_count"] += 1
        else:
            state["repeat_count"] = 1
        if state["repeat_count"] >= REPEAT_LIMIT:
            reason = "repeat"
        elif state["round"] >= state["round_cap"]:
            reason = "cap"
        else:
            reason = None
        if reason and all(p.startswith(METRIC_MISS) for p in prints):
            reason = "target"
        if reason:
            state["stall"] = {"reason": reason, "detail": "; ".join(prints)}
            outcome = f"stall:{reason}"
        else:
            outcome = "continue"
    state["last_fingerprints"] = prints
    if report.get("test_count") is not None:
        state["test_count"] = report["test_count"]
    try:
        state["round_commit"] = head()
    except VerkError:
        pass
    state["round"] += 1
    save_state(state)
    emit(outcome)


# ---------------------------------------------------------------- stop-hook

def stop_decision(event: dict):
    """The Stop hook's block reason, or None to let the turn end."""
    session = event.get("session_id")
    cwd = event.get("cwd") or os.getcwd()
    proc = subprocess.run(["git", "rev-parse", "--show-toplevel"], cwd=cwd,
                          capture_output=True, text=True)
    if proc.returncode != 0:
        return None
    path = Path(proc.stdout.strip()) / STATE_PATH
    if not path.exists():
        return None
    state = json.loads(path.read_text())
    if not session or state.get("session_id") != session:
        return None  # another session in the same repo: never block it
    phase = state.get("phase")
    if phase not in UNATTENDED_PHASES or state.get("stall"):
        return None
    return STOP_REASON.format(
        phase=phase,
        gates=PLUGIN_ROOT / "skills/verk/references/gates.md",
        skill=PLUGIN_ROOT / "skills/verk/SKILL.md",
        script=PLUGIN_ROOT / "scripts/verk.py",
        decisions=state.get("decisions_file") or "the decisions file",
    )


def cmd_stop_hook(args) -> None:
    # A hook must never trap a session: any problem lets the turn end.
    try:
        reason = stop_decision(json.load(sys.stdin))
    except Exception:  # noqa: BLE001
        return
    if reason:
        print(json.dumps({"decision": "block", "reason": reason}))


# ---------------------------------------------------------------- main

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="verk.py", description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("locate", help="find an installed plugin")
    p.add_argument("name")
    p.set_defaults(func=cmd_locate)

    p = sub.add_parser("repo-kind", help="print 'empty' or 'existing'")
    p.set_defaults(func=cmd_repo_kind)

    p = sub.add_parser("slug", help="make a free branch slug from text")
    p.add_argument("text")
    p.set_defaults(func=cmd_slug)

    p = sub.add_parser("state", help="read or update .verk/state.json")
    ssub = p.add_subparsers(dest="action", required=True)
    s = ssub.add_parser("init")
    s.add_argument("--slug", required=True)
    s.add_argument("--kind", choices=KINDS, default="empty")
    s.add_argument("--base-branch", required=True)
    s.add_argument("--egm-root", required=True)
    s.add_argument("--egm-version", required=True)
    s.add_argument("--conventions", default=None)
    s = ssub.add_parser("get")
    s.add_argument("key", nargs="?")
    s = ssub.add_parser("set")
    s.add_argument("assignment", help="phase=<value>")
    ssub.add_parser("set-freeze")
    s = ssub.add_parser("set-session")
    s.add_argument("session_id", nargs="?", default=None)
    s = ssub.add_parser("set-stall")
    s.add_argument("reason")
    s.add_argument("detail", nargs="?", default="")
    s = ssub.add_parser("answer-stall")
    s.add_argument("choice", choices=("hint", "more", "retry", "stop"))
    s.add_argument("text", nargs="?")
    p.set_defaults(func=cmd_state)

    p = sub.add_parser("check-plan", help="validate the design doc's Verification Plan")
    p.add_argument("doc", nargs="?")
    p.add_argument("--kind", choices=KINDS, default=None)
    p.set_defaults(func=cmd_check_plan)

    p = sub.add_parser("verify", help="run the Verification Plan checks")
    p.add_argument("out")
    p.add_argument("--plan", default=None, help="run this JSON plan file without state")
    p.set_defaults(func=cmd_verify)

    p = sub.add_parser("baseline", help="run the plan on the base code as round 0")
    p.add_argument("out", nargs="?", default=".verk/rounds/0/verify.json")
    p.set_defaults(func=cmd_baseline)

    p = sub.add_parser("stop-hook", help="Stop hook: keep an unattended run going")
    p.set_defaults(func=cmd_stop_hook)

    p = sub.add_parser("stall", help="update counters from a verify report")
    p.add_argument("report")
    p.set_defaults(func=cmd_stall)
    return parser


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    try:
        args.func(args)
    except VerkError as exc:
        print(f"verk: {exc}", file=sys.stderr)
        return exc.code
    return 0


if __name__ == "__main__":
    sys.exit(main())
