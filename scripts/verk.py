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
import subprocess
import sys
import tempfile
from pathlib import Path

STATE_PATH = Path(".verk/state.json")
PHASES = ("preflight", "brainstorm", "draft", "review", "freeze",
          "implement", "pr", "done", "stopped")
ROOT_ALLOW = ("README*", "LICENSE*", ".gitignore", ".gitattributes", ".editorconfig")
ID_RE = re.compile(r"^[a-z0-9-]+$")
PATH_RE = re.compile(r"(?<![\w.])/[^\s:'\"]+")
HEX_RE = re.compile(r"\b[0-9a-f]{7,}\b", re.IGNORECASE)
DIGIT_RE = re.compile(r"\d+")
ERROR_RE = re.compile(r"error|fail|assert", re.IGNORECASE)
TAIL_LINES = 40
DEFAULT_TIMEOUT = 120
REPEAT_LIMIT = 3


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
    return json.loads(STATE_PATH.read_text())


def save_state(state: dict) -> None:
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=STATE_PATH.parent, prefix=".state-", suffix=".json")
    with os.fdopen(fd, "w") as fh:
        json.dump(state, fh, indent=2, sort_keys=True)
        fh.write("\n")
    os.replace(tmp, STATE_PATH)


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


# ---------------------------------------------------------------- check-empty

def allowed(path: str) -> bool:
    if path.startswith(".github/"):
        return True
    return "/" not in path and any(fnmatch.fnmatchcase(path, pat) for pat in ROOT_ALLOW)


def cmd_check_empty(args) -> None:
    files = [f for f in git("ls-files").stdout.splitlines() if f]
    extra = [f for f in files if not allowed(f)]
    if extra:
        emit({"not_allowed": extra})
        raise SystemExit(1)
    emit("ok")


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
            "version": 1,
            "phase": "preflight",
            "slug": args.slug,
            "branch": f"verk/{args.slug}",
            "base_branch": args.base_branch,
            "egm": {"root": args.egm_root, "version": args.egm_version},
            "conventions": args.conventions,
            "design_doc": f"docs/designs/{args.slug}.md",
            "freeze_commit": None,
            "round_commit": None,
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


def plan_errors(plan) -> list:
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
        elif cid in seen:
            errors.append(f"{where}: duplicate id '{cid}'")
        else:
            seen.add(cid)
        if not isinstance(check.get("command"), str) or not check["command"].strip():
            errors.append(f"{where}: command must be a non-empty string")
        timeout = check.get("timeout_s")
        if timeout is not None and (not isinstance(timeout, int) or isinstance(timeout, bool) or timeout <= 0):
            errors.append(f"{where}: timeout_s must be a positive integer")
        regex = check.get("count_regex")
        if regex is not None:
            try:
                if re.compile(regex).groups != 1:
                    errors.append(f"{where}: count_regex must have exactly one group")
            except (re.error, TypeError):
                errors.append(f"{where}: count_regex does not compile")
    if not any(isinstance(c, dict) and str(c.get("id", "")).startswith("tests") for c in checks):
        errors.append("at least one check id must start with 'tests'")
    return errors


def doc_path(state: dict) -> Path:
    return repo_root() / state["design_doc"]


def cmd_check_plan(args) -> None:
    doc = Path(args.doc) if args.doc else doc_path(load_state())
    errors = plan_errors(extract_plan(doc))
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


def run_check(check: dict, cwd: Path) -> tuple:
    timeout = check.get("timeout_s") or DEFAULT_TIMEOUT
    try:
        proc = subprocess.run(["bash", "-c", check["command"]], cwd=cwd,
                              capture_output=True, text=True, timeout=timeout)
        out, err, code, timed_out = proc.stdout, proc.stderr, proc.returncode, False
    except subprocess.TimeoutExpired as exc:
        out = exc.stdout.decode() if isinstance(exc.stdout, bytes) else (exc.stdout or "")
        err = exc.stderr.decode() if isinstance(exc.stderr, bytes) else (exc.stderr or "")
        code, timed_out = -1, True
    result = {
        "id": check["id"],
        "passed": code == 0,
        "exit_code": code,
        "stdout_tail": tail(out),
        "stderr_tail": tail(err),
        "first_error_line": "" if code == 0 else first_error_line(out, err, code, timed_out),
    }
    count = None
    if check.get("count_regex") and check["id"].startswith("tests"):
        matches = re.findall(check["count_regex"], out + "\n" + err)
        if matches:
            count = sum(int(m) for m in matches if str(m).isdigit())
    return result, count


def cmd_verify(args) -> None:
    state = load_state()
    root = repo_root()
    doc = root / state["design_doc"]
    plan = extract_plan(doc)
    errors = plan_errors(plan)
    if errors:
        raise VerkError("invalid Verification Plan: " + "; ".join(errors))
    unchanged = True
    if state.get("freeze_commit"):
        diff = git("diff", "--quiet", state["freeze_commit"], "--", state["design_doc"], check=False)
        unchanged = diff.returncode == 0
    checks, counts = [], []
    for check in plan["checks"]:
        result, count = run_check(check, root)
        checks.append(result)
        if count is not None:
            counts.append(count)
    report = {
        "round": state["round"],
        "doc_unchanged": unchanged,
        "test_count": sum(counts) if counts else None,
        "checks": checks,
    }
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2) + "\n")
    emit("ok" if unchanged and all(c["passed"] for c in checks) else "failed")


# ---------------------------------------------------------------- stall

def normalize(line: str) -> str:
    line = PATH_RE.sub("<path>", line)
    line = HEX_RE.sub("<hex>", line)
    line = DIGIT_RE.sub("N", line)
    return " ".join(line.split())


def fingerprints(report: dict, previous_count) -> list:
    prints = [f"{c['id']}|{c['exit_code']}|{normalize(c.get('first_error_line', ''))}"
              for c in report["checks"] if not c["passed"]]
    if not report.get("doc_unchanged", True):
        prints.append("design-doc-modified")
    count = report.get("test_count")
    if count == 0:
        prints.append("no-tests")
    elif count is not None and previous_count is not None and count < previous_count:
        prints.append("tests-dropped")
    return sorted(set(prints))


def cmd_stall(args) -> None:
    state = load_state()
    report = json.loads(Path(args.report).read_text())
    prints = fingerprints(report, state.get("test_count"))
    if not prints:
        outcome = "pass"
    else:
        if prints == state.get("last_fingerprints"):
            state["repeat_count"] += 1
        else:
            state["repeat_count"] = 1
        if state["repeat_count"] >= REPEAT_LIMIT:
            state["stall"] = {"reason": "repeat", "detail": "; ".join(prints)}
            outcome = "stall:repeat"
        elif state["round"] >= state["round_cap"]:
            state["stall"] = {"reason": "cap", "detail": "; ".join(prints)}
            outcome = "stall:cap"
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


# ---------------------------------------------------------------- main

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="verk.py", description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("locate", help="find an installed plugin")
    p.add_argument("name")
    p.set_defaults(func=cmd_locate)

    p = sub.add_parser("check-empty", help="check the repo is empty or near-empty")
    p.set_defaults(func=cmd_check_empty)

    p = sub.add_parser("slug", help="make a free branch slug from text")
    p.add_argument("text")
    p.set_defaults(func=cmd_slug)

    p = sub.add_parser("state", help="read or update .verk/state.json")
    ssub = p.add_subparsers(dest="action", required=True)
    s = ssub.add_parser("init")
    s.add_argument("--slug", required=True)
    s.add_argument("--base-branch", required=True)
    s.add_argument("--egm-root", required=True)
    s.add_argument("--egm-version", required=True)
    s.add_argument("--conventions", default=None)
    s = ssub.add_parser("get")
    s.add_argument("key", nargs="?")
    s = ssub.add_parser("set")
    s.add_argument("assignment", help="phase=<value>")
    ssub.add_parser("set-freeze")
    s = ssub.add_parser("set-stall")
    s.add_argument("reason")
    s.add_argument("detail", nargs="?", default="")
    s = ssub.add_parser("answer-stall")
    s.add_argument("choice", choices=("hint", "more", "retry", "stop"))
    s.add_argument("text", nargs="?")
    p.set_defaults(func=cmd_state)

    p = sub.add_parser("check-plan", help="validate the design doc's Verification Plan")
    p.add_argument("doc", nargs="?")
    p.set_defaults(func=cmd_check_plan)

    p = sub.add_parser("verify", help="run the Verification Plan checks")
    p.add_argument("out")
    p.set_defaults(func=cmd_verify)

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
