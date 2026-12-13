#!/usr/bin/env python3
"""verk helper: plugin lookup, state, verification and stall detection.

Run from the target repo:  python3 verk.py <command> [args]
Standard library only. Every command prints JSON or one word and exits
non-zero on error.
"""
from __future__ import annotations

import argparse
import errno
import fnmatch
import json
import os
import re
import statistics
import subprocess
import sys
import tempfile
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

STATE_PATH = Path(".verk/state.json")
STATE_VERSION = 3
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
# Keys added in state version 3 (the live view). A run id is never invented on
# load: set-session gives an old run one when it resumes.
V3_DEFAULTS = {
    "run_id": None,
    "started_at": None,
    "updated_at": None,
    "finished_at": None,
    "pr_url": None,
}
STATE_DEFAULTS = dict(V1_DEFAULTS, **V3_DEFAULTS)
FINISHED_PHASES = ("done", "stopped")

# ---- live view: run index and event log
RUN_INDEX_LIMIT = 200
EVENTS_NAME = "events.jsonl"
EVENTS_OLD_NAME = "events.1.jsonl"
EVENTS_LOCK_NAME = "events.lock"
EVENTS_ROTATE_BYTES = 1024 * 1024
EVENT_MAX_BYTES = 4096
EVENT_LOCK_SECONDS = 1.0
# Character limits of the free-text event fields, '…' included.
TEXT_LIMITS = {"summary": 160, "detail": 600, "first_error_line": 300,
               "description": 120, "prompt": 600, "answer": 800}
SHRINK_ORDER = ("answer", "prompt", "detail")
REDACTED = "[redacted]"
SECRET_RES = (
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]+"),
    re.compile(r"\bsk-ant-[A-Za-z0-9_-]+"),
    re.compile(r"\bxox[abpr]-[A-Za-z0-9-]+"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
)
SECRET_VALUE_RES = (
    re.compile(r"(\bBearer\s+)[^\s'\"]+"),
    re.compile(r"(\b(?:token|secret|password|api_key)\s*[=:]\s*)[^\s'\",;&]+", re.IGNORECASE),
)
BASE64_RE = re.compile(r"[A-Za-z0-9+/]{32,}={0,2}")
GIT_SHA_RE = re.compile(r"[0-9a-f]{40}")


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


def backfill(state: dict) -> dict:
    for key, value in STATE_DEFAULTS.items():
        state.setdefault(key, value)
    return state


def load_state() -> dict:
    if not STATE_PATH.exists():
        raise VerkError("no verk state in this repository (.verk/state.json)", 3)
    return backfill(json.loads(STATE_PATH.read_text()))


def atomic_write(path, text: str) -> None:
    """Write text to path so a reader sees the old or the new file, never half."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix="." + path.stem + "-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def save_state(state: dict) -> None:
    state["version"] = STATE_VERSION
    state["updated_at"] = now_iso()
    atomic_write(STATE_PATH, json.dumps(state, indent=2, sort_keys=True) + "\n")


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def verk_home() -> Path:
    override = os.environ.get("VERK_HOME")
    return Path(override) if override else Path.home() / ".verk"


def is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


# ---------------------------------------------------------------- events

def truncate(text: str, limit: int) -> str:
    if limit <= 0:
        return ""
    if len(text) <= limit:
        return text
    return text[:limit - 1] + "\u2026"


def _mask_base64(match) -> str:
    run = match.group(0)
    if GIT_SHA_RE.fullmatch(run):
        return run  # a git commit id, not a secret
    if re.search(r"\d", run) and re.search(r"[A-Za-z]", run):
        return REDACTED
    return run


def redact(text, limit=None):
    """Mask secrets in free text, then cut it to limit characters."""
    if text is None:
        return None
    text = str(text)
    for regex in SECRET_RES:
        text = regex.sub(REDACTED, text)
    for regex in SECRET_VALUE_RES:
        text = regex.sub(lambda m: m.group(1) + REDACTED, text)
    text = BASE64_RE.sub(_mask_base64, text)
    return truncate(text, limit) if limit else text


def _event_line(event: dict) -> bytes:
    return (json.dumps(event, ensure_ascii=False) + "\n").encode("utf-8")


def build_event(session, source: str, kind: str, summary: str, fields: dict) -> dict:
    event = {"v": 1, "ts": now_iso(), "session": session, "source": source,
             "kind": kind, "summary": redact(summary, TEXT_LIMITS["summary"])}
    for key, value in fields.items():
        if key in TEXT_LIMITS and value is not None:
            value = redact(value, TEXT_LIMITS[key])
        event[key] = value
    # Halve the long excerpts in turn until the line fits.
    while len(_event_line(event)) > EVENT_MAX_BYTES:
        shrunk = False
        for key in SHRINK_ORDER:
            value = event.get(key)
            if isinstance(value, str) and len(value) > 1:
                event[key] = truncate(value, len(value) // 2)
                shrunk = True
                if len(_event_line(event)) <= EVENT_MAX_BYTES:
                    break
        if not shrunk:
            return None
    return event


def _lock(fh) -> bool:
    import fcntl
    deadline = time.monotonic() + EVENT_LOCK_SECONDS
    while True:
        try:
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except OSError as exc:
            if exc.errno not in (errno.EAGAIN, errno.EACCES, errno.EWOULDBLOCK):
                return False
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.02)


def append_event(repo_dir, kind: str, summary: str, *, source: str = "verk", **fields) -> None:
    """Append one line to <repo_dir>/.verk/events.jsonl. Never raises.

    Writes only when the repo has a verk run (.verk/state.json exists), so a
    repo without a run never gets a .verk folder.
    """
    try:
        verk_dir = Path(repo_dir) / ".verk"
        state_file = verk_dir / "state.json"
        if not state_file.exists():
            return
        try:
            session = json.loads(state_file.read_text()).get("session_id")
        except Exception:  # noqa: BLE001
            session = None
        event = build_event(session, source, kind, summary, fields)
        if event is None:
            return
        line = _event_line(event)
        with open(verk_dir / EVENTS_LOCK_NAME, "a") as lock:
            if not _lock(lock):
                return
            path = verk_dir / EVENTS_NAME
            try:
                if path.stat().st_size >= EVENTS_ROTATE_BYTES:
                    os.replace(path, verk_dir / EVENTS_OLD_NAME)
            except FileNotFoundError:
                pass
            fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
            try:
                os.write(fd, line)
            finally:
                os.close(fd)
    except Exception:  # noqa: BLE001
        return


# ---------------------------------------------------------------- run index

def new_run_id() -> str:
    return uuid.uuid4().hex[:12]


def prune_index(runs: Path, limit: int = RUN_INDEX_LIMIT) -> None:
    entries = []
    for path in runs.glob("*.json"):
        try:
            registered = json.loads(path.read_text()).get("registered_at") or ""
        except Exception:  # noqa: BLE001
            registered = ""
        entries.append((str(registered), path.name, path))
    entries.sort()
    for _, _, path in entries[:max(0, len(entries) - limit)]:
        try:
            path.unlink()
        except OSError:
            pass


def register_run(state: dict, repo, prune: bool = False) -> None:
    """Write verk_home()/runs/<run_id>.json for this run. Never raises."""
    try:
        run_id = state.get("run_id")
        if not run_id:
            return
        runs = verk_home() / "runs"
        entry = {"v": 1, "repo": os.path.realpath(str(repo)), "slug": state.get("slug"),
                 "run_id": run_id, "started_at": state.get("started_at"),
                 "registered_at": now_iso()}
        atomic_write(runs / f"{run_id}.json", json.dumps(entry, sort_keys=True) + "\n")
        if prune:
            prune_index(runs)
    except Exception as exc:  # noqa: BLE001
        print(f"verk: warning: could not write the run index: {exc}", file=sys.stderr)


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

def archive_verk_dir() -> None:
    """Move an earlier run's .verk/ entries (except old/) to .verk/old/<stamp>/."""
    verk_dir = STATE_PATH.parent
    old = verk_dir / "old"
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    target, n = old / stamp, 2
    while target.exists():
        target = old / f"{stamp}-{n}"
        n += 1
    target.mkdir(parents=True)
    for entry in sorted(verk_dir.iterdir()):
        if entry.name != "old":
            os.rename(entry, target / entry.name)


def set_phase(state: dict, phase: str) -> None:
    state["phase"] = phase
    if phase in FINISHED_PHASES:
        state["finished_at"] = now_iso()


def cmd_state(args) -> None:
    action = args.action
    here = Path.cwd()
    if action == "init":
        if STATE_PATH.exists():
            archive_verk_dir()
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
            "run_id": new_run_id(),
            "started_at": now_iso(),
            "updated_at": None,
            "finished_at": None,
            "pr_url": None,
        }
        env_session = os.environ.get("CLAUDE_CODE_SESSION_ID")
        if env_session:
            state["session_id"] = env_session
        save_state(state)
        register_run(state, here, prune=True)
        append_event(here, "run_started", f"run started: {args.slug}",
                     slug=args.slug, run_id=state["run_id"])
        append_event(here, "phase", "phase: preflight", phase="preflight")
        emit(state)
        return

    state = load_state()
    if action == "get":
        emit(state if args.key is None else state.get(args.key))
        return
    events, register = [], False
    if action == "set":
        key, _, value = args.assignment.partition("=")
        if key != "phase" or value not in PHASES:
            raise VerkError(f"only phase=<{'|'.join(PHASES)}> can be set")
        set_phase(state, value)
        events = [("phase", f"phase: {value}", {"phase": value})]
    elif action == "set-freeze":
        state["freeze_commit"] = state["round_commit"] = head()
        try:
            harness = extract_plan(doc_path(state)).get("harness")
        except VerkError:
            harness = None  # check-plan runs before freeze; a missing plan has no harness
        state["mode"] = "harness" if harness else "build"
        commit = state["freeze_commit"]
        events = [("freeze", f"design frozen at {commit[:7]}", {"commit": commit})]
    elif action == "set-session":
        session = args.session_id
        if not session or session.startswith("${"):  # placeholder left unsubstituted
            session = os.environ.get("CLAUDE_CODE_SESSION_ID")
        if not session:
            raise VerkError("no session id: pass one, or run inside Claude Code")
        state["session_id"] = session
        if not state.get("run_id"):
            # A run started before the live view: give it an id now.
            state["run_id"] = new_run_id()
            state["started_at"] = state.get("started_at") or now_iso()
        register = True
        events = [("session", "session recorded", {})]
    elif action == "set-pr":
        state["pr_url"] = args.url
        events = [("pr_opened", "PR opened", {"url": args.url})]
    elif action == "set-stall":
        state["stall"] = {"reason": args.reason, "detail": args.detail}
        events = [("stall_raised", f"stalled: {args.reason}",
                   {"reason": args.reason, "detail": args.detail})]
    elif action == "answer-stall":
        choice = args.choice
        events = [("stall_answered", f"stall answered: {choice}", {"choice": choice})]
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
            set_phase(state, "stopped")
            events.append(("phase", "phase: stopped", {"phase": "stopped"}))
    save_state(state)
    if register:
        register_run(state, here)
    for kind, summary, fields in events:
        append_event(here, kind, summary, **fields)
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

def check_events(repo_dir, round_label):
    """An on_check callback for run_plan that logs each check."""
    def on_check(stage, check, result):
        if check_kind(check) == "manual":
            return
        cid = check.get("id")
        if stage == "started":
            append_event(repo_dir, "check_started", f"check {cid} started",
                         round=round_label, check=cid)
            return
        passed = bool(result.get("passed"))
        line = result.get("first_error_line") or ""
        summary = f"check {cid} passed" if passed else f"check {cid} failed: {line}"
        append_event(repo_dir, "check_finished", summary, round=round_label, check=cid,
                     passed=passed, first_error_line=line)
    return on_check


def logged_run_plan(plan: dict, root: Path, mode: str, state, round_label):
    """run_plan with verify_started/check_*/verify_finished events."""
    here = Path.cwd()
    append_event(here, "verify_started", f"verify round {round_label} started",
                 round=round_label)
    return run_plan(plan, root, mode, state, on_check=check_events(here, round_label))


def log_verify_finished(round_label, ok: bool) -> None:
    append_event(Path.cwd(), "verify_finished",
                 f"verify round {round_label} {'passed' if ok else 'failed'}",
                 round=round_label, passed=ok)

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


def run_plan(plan: dict, root: Path, mode: str, state, on_check=None) -> tuple:
    checks, counts = [], []
    for check in plan["checks"]:
        if on_check:
            on_check("started", check, None)
        result, count = run_check(check, root, mode, state)
        if on_check:
            on_check("finished", check, result)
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
        round_label = "probe"
        checks, count = logged_run_plan(plan, root, "probe", None, round_label)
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
        round_label = state["round"]
        checks, count = logged_run_plan(plan, root, state.get("mode") or "build", state,
                                        round_label)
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
    atomic_write(Path(args.out), json.dumps(report, indent=2) + "\n")
    log_verify_finished(round_label, ok)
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
    checks, count = logged_run_plan(plan, root, "baseline", state, 0)
    report = {"round": 0, "mode": "baseline", "doc_unchanged": True, "test_count": count,
              "out_of_scope": [], "harness_modified": False, "checks": checks}
    atomic_write(Path(args.out), json.dumps(report, indent=2) + "\n")
    log_verify_finished(0, all(c["passed"] for c in checks))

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
    raised = None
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
            raised = state["stall"]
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
    if raised:
        append_event(Path.cwd(), "stall_raised", f"stalled: {raised['reason']}",
                     reason=raised["reason"], detail=raised["detail"])
    emit(outcome)


# ---------------------------------------------------------------- hooks

def find_repo_dir(cwd) -> "Path | None":
    """The first folder at or above cwd that holds .git (a folder, or a file in
    a worktree). No subprocess: hooks run in every session."""
    path = Path(cwd).resolve()
    for folder in (path, *path.parents):
        if (folder / ".git").exists():
            return folder
    return None


def resolve_run(event: dict):
    """(run_dir, state) for the verk run this hook event belongs to, or None."""
    session = event.get("session_id")
    if not session:
        return None
    repo = find_repo_dir(event.get("cwd") or os.getcwd())
    if repo is None:
        return None
    path = repo / STATE_PATH
    if not path.exists():
        return None
    state = backfill(json.loads(path.read_text()))
    if state.get("session_id") != session:
        return None  # another session in the same repo
    return repo, state


def stop_decision(state: dict):
    """The Stop hook's block reason, or None to let the turn end."""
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
        run = resolve_run(json.load(sys.stdin))
        reason = stop_decision(run[1]) if run else None
    except Exception:  # noqa: BLE001
        return
    if reason:
        print(json.dumps({"decision": "block", "reason": reason}))
        sys.stdout.flush()
    if run:
        try:
            append_event(run[0], "turn_end", "turn ended", blocked=bool(reason))
        except Exception:  # noqa: BLE001
            pass


def text_or_none(value):
    return value if isinstance(value, str) else None


def hook_event(event: dict) -> None:
    name = event.get("hook_event_name")
    if name == "PreToolUse":
        if event.get("tool_name") not in ("Agent", "Task"):
            return
        run = resolve_run(event)
        if not run:
            return
        tool_input = event.get("tool_input")
        tool_input = tool_input if isinstance(tool_input, dict) else {}
        agent_type = text_or_none(tool_input.get("subagent_type"))
        description = text_or_none(tool_input.get("description"))
        summary = f"{agent_type or 'agent'} started"
        if description:
            summary += f": {description}"
        append_event(run[0], "agent_started", summary, source="hook",
                     agent_type=agent_type, parent_type=text_or_none(event.get("agent_type")),
                     description=description, prompt=text_or_none(tool_input.get("prompt")))
    elif name == "SubagentStop":
        run = resolve_run(event)
        if not run:
            return
        agent_type = text_or_none(event.get("agent_type"))
        if not agent_type:
            return  # Claude Code's own helper agents: no start, private answers
        append_event(run[0], "agent_finished", f"{agent_type or 'agent'} finished",
                     source="hook", agent_type=agent_type,
                     agent_id=text_or_none(event.get("agent_id")),
                     answer=text_or_none(event.get("last_assistant_message")))


def cmd_hook(args) -> None:
    """PreToolUse(Agent|Task) and SubagentStop: log to the run's event log.
    Prints nothing and exits 0 on every path, so no tool call is changed."""
    try:
        event = json.load(sys.stdin)
        if isinstance(event, dict):
            hook_event(event)
    except Exception:  # noqa: BLE001
        pass


# ---------------------------------------------------------------- live

def cmd_live(args) -> None:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import verk_live  # noqa: E402  (only the live command needs it)
    code = verk_live.main(args)
    if code:
        raise SystemExit(code)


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
    s = ssub.add_parser("set-pr")
    s.add_argument("url")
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

    p = sub.add_parser("hook", help="agent hooks: log subagent starts and finishes")
    p.set_defaults(func=cmd_hook)

    p = sub.add_parser("live", help="start or stop the live view server")
    p.add_argument("action", nargs="?", choices=("stop", "stamp"), default=None,
                   help="stop the server, or stamp the built page (contributors)")
    p.add_argument("--port", type=int, default=7319)
    p.add_argument("--foreground", action="store_true", help="serve in this process")
    p.set_defaults(func=cmd_live)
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
