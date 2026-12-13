"""verk live view: a read-only web page of every verk run on this machine.

Imported only by `verk.py live` and the tests. Standard library only.

The server reads a run's files (see the design's file table) and turns them
into one JSON snapshot. The page that draws it is a built React app: its
source is in web/, and `npm run build` there writes scripts/live/index.html,
scripts/live/assets/ and scripts/live/build.json, which are committed so users
never need Node. Nothing here writes to a run's files or to the run index; the
only file it writes is ~/.verk/live.json, at start (and build.json, when a
contributor runs `verk.py live stamp`).
"""
from __future__ import annotations

import errno
import hashlib
import http.client
import http.server
import json
import os
import re
import shutil
import signal
import socket
import stat
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

import verk
from verk import (PHASES, STATE_DEFAULTS, UNATTENDED_PHASES, atomic_write, now_iso,  # noqa: F401
                  redact, verk_home)

API = 1
APP = "verk-live"
DEFAULT_PORT = 7319
HERE = Path(__file__).resolve().parent
PAGE = HERE / "live" / "index.html"
ASSETS = HERE / "live" / "assets"
STAMP = HERE / "live" / "build.json"
WEB = HERE.parent / "web"
VERK_SCRIPT = HERE / "verk.py"
PLUGIN_JSON = HERE.parent / ".claude-plugin" / "plugin.json"

RUN_ID_RE = re.compile(r"^[a-f0-9]{12}$")
CONTAINER_NAME_RE = re.compile(r"^verk-[A-Za-z0-9_.-]+$")
CONTAINER_RUN_RE = re.compile(r"^c-(verk-[A-Za-z0-9_.-]+)~([a-f0-9]{12})$")
ATTENDED_PHASES = ("preflight", "brainstorm")
SILENT_S = 20 * 60
SILENT_OPEN_S = 60 * 60
SILENT_ATTENDED_S = 2 * 60 * 60
MISSING_KEEP_S = 72 * 60 * 60
EVENTS_SHOWN = 100
TEXT_MAX = 160
LINE_MAX = 300
DISCOVERY_TTL_S = 5.0
DOCKER_TIMEOUT_S = 3
CONTAINER_TIMEOUT_S = 2
CONTAINER_MAX_BYTES = 2 * 1024 * 1024
HEALTH_TIMEOUT_S = 1
START_WAIT_S = 5
PORT_FREE_WAIT_S = 3
LOOPBACK_NAMES = ("127.0.0.1", "localhost", "[::1]")
CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
       "img-src 'self' data:; font-src 'self'; connect-src 'self'; base-uri 'none'; "
       "form-action 'none'; frame-ancestors 'none'")

# The built page's files: only names like these, directly in ASSETS.
ASSET_RE = re.compile(r"^[A-Za-z0-9._-]+\.(js|css|woff2|svg)$")
ASSET_TYPES = {
    "js": "text/javascript; charset=utf-8",
    "css": "text/css; charset=utf-8",
    "woff2": "font/woff2",
    "svg": "image/svg+xml",
}
# The web/ files whose hash build.json records, besides everything in web/src/.
WEB_SOURCE_FILES = ("index.html", "package.json", "package-lock.json", "vite.config.ts",
                    "components.json")

# Agent list.
REVIEWER_TYPE_RE = re.compile(r"^egm:egm-[a-z0-9-]+$")
REVIEWER_FILE_RE = re.compile(r"^(brainstorm|draft|review)-(egm-[a-z0-9-]+)-\d+(?:-\d+)?\.md$")
AGENTS_MAX = 300
RESULT_MAX = 4000
RESULT_READ_MAX = 65536

# (id, title, phase) of the seven flow columns.
COLUMNS = (
    ("00", "Preflight", "preflight"),
    ("01", "Brainstorm", "brainstorm"),
    ("02", "Draft", "draft"),
    ("03", "Review", "review"),
    ("04", "Freeze + baseline", "freeze"),
    ("05", "Implement", "implement"),
    ("06", "PR", "pr"),
)
PHASE_COLUMN = {phase: i for i, (_, _, phase) in enumerate(COLUMNS)}

# The stall question's choices per reason. skills/verk/SKILL.md step 10 has
# the same table; tests/test_live.py keeps the two equal.
STALL_CHOICES = {
    "repeat": ("Hint and continue", "More rounds", "Stop"),
    "cap": ("Hint and continue", "More rounds", "Stop"),
    "refused": ("Hint and continue", "Stop"),
    "uncommitted": ("Hint and continue", "Stop"),
    "egm:*": ("Retry phase", "Stop"),
    "script:*": ("Retry phase", "Stop"),
    "target": (),  # no question is asked: the run opens an evaluation PR
}
FALLBACK_CHOICES = ("Stop",)

# The PR body's order of decision sources.
SOURCE_ORDER = ("judgment (unlisted gate)", "judgment", "research", "repo",
                "convention", "brief")


class LiveError(Exception):
    """An error reported as 'verk: <message>' with exit code 1."""


def stall_choices(reason) -> list:
    reason = str(reason or "")
    if reason in STALL_CHOICES:
        return list(STALL_CHOICES[reason])
    prefix = reason.split(":", 1)[0]
    if ":" in reason and f"{prefix}:*" in STALL_CHOICES:
        return list(STALL_CHOICES[f"{prefix}:*"])
    return list(FALLBACK_CHOICES)


# ---------------------------------------------------------------- reading files

def parse_ts(value):
    if not isinstance(value, str):
        return None
    try:
        return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(
            tzinfo=timezone.utc).timestamp()
    except ValueError:
        return None


def iso(ts):
    if ts is None:
        return None
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def mtime(path: Path):
    try:
        return path.stat().st_mtime
    except OSError:
        return None


def rel(repo: Path, path: Path) -> str:
    try:
        return str(path.relative_to(repo))
    except ValueError:
        return path.name


def read_json(repo: Path, path: Path, errors: list):
    """The parsed object at path, None if it's missing; a broken file adds an
    errors entry and gives None."""
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    except OSError as exc:
        errors.append({"file": rel(repo, path), "message": str(exc)})
        return None
    try:
        value = json.loads(text)
    except ValueError as exc:
        errors.append({"file": rel(repo, path), "message": f"not valid JSON: {exc}"})
        return None
    if not isinstance(value, dict):
        errors.append({"file": rel(repo, path), "message": "not a JSON object"})
        return None
    return value


def read_verify(repo: Path, path: Path, errors: list):
    """A verify.json without its output tails, which never leave the server."""
    report = read_json(repo, path, errors)
    if report is None:
        return None
    checks = report.get("checks")
    clean = []
    for check in checks if isinstance(checks, list) else []:
        if isinstance(check, dict):
            clean.append({k: v for k, v in check.items()
                          if k not in ("stdout_tail", "stderr_tail")})
    report["checks"] = clean
    return report


def read_rounds(repo: Path, errors: list) -> dict:
    rounds = {}
    base = repo / ".verk" / "rounds"
    try:
        entries = list(base.iterdir())
    except OSError:
        return rounds
    for entry in entries:
        if entry.name.isdigit():
            report = read_verify(repo, entry / "verify.json", errors)
            if report is not None:
                rounds[int(entry.name)] = report
    return rounds


def safe_path(repo: Path, value):
    """repo/value for a relative path from state, or None."""
    if not isinstance(value, str) or not value or value.startswith("/"):
        return None
    if ".." in Path(value).parts:
        return None
    return repo / value


def first_h1(path) -> "str | None":
    if path is None:
        return None
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                if line.startswith("# "):
                    return verk.truncate(line[2:].strip(), TEXT_MAX)
    except OSError:
        return None
    return None


def read_text(path):
    if path is None:
        return None
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None


def read_events(repo: Path, limit=None) -> list:
    """Events from events.1.jsonl then events.jsonl, oldest first. A line that
    doesn't parse (a torn write) is skipped."""
    events = []
    for name in (verk.EVENTS_OLD_NAME, verk.EVENTS_NAME):
        try:
            data = (Path(repo) / ".verk" / name).read_bytes()
        except OSError:
            continue
        for line in data.splitlines():
            try:
                event = json.loads(line.decode("utf-8"))
            except ValueError:
                continue
            if isinstance(event, dict) and isinstance(event.get("kind"), str):
                events.append(event)
    return events[-limit:] if limit else events


def read_index(home) -> list:
    """Run index entries, newest registration first."""
    entries = []
    runs = Path(home) / "runs"
    try:
        paths = list(runs.glob("*.json"))
    except OSError:
        return entries
    for path in paths:
        try:
            entry = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(entry, dict) and RUN_ID_RE.match(str(entry.get("run_id") or "")) \
                and isinstance(entry.get("repo"), str):
            entries.append(entry)
    entries.sort(key=lambda e: str(e.get("registered_at") or ""), reverse=True)
    return entries


def plugin_version() -> "str | None":
    try:
        return json.loads(PLUGIN_JSON.read_text()).get("version")
    except (OSError, ValueError):
        return None


# ---------------------------------------------------------------- open items and status

def is_phantom(event: dict) -> bool:
    """An agent_finished without an agent_type: Claude Code's own helper
    agents log these, with no matching start and private answers."""
    return event.get("kind") == "agent_finished" and not event.get("agent_type")


def agent_pairs(events: list) -> list:
    """Agent starts paired with their finishes, in start order: one pass.

    Each entry is a dict: start (the agent_started event), index (its position
    in events), phase (the run phase in effect at the start), finishes (a list
    of (index, event)), agent_id and uncertain. A finish whose agent_id equals
    that of an entry already closed merges into it; any other finish closes
    the oldest open start of its agent_type, and the pairing is uncertain when
    more than one start of that type was open.
    """
    entries, open_by_type, by_id = [], {}, {}
    phase = None
    for index, event in enumerate(events):
        kind = event.get("kind")
        if kind == "run_started":
            phase = "preflight"
        elif kind == "phase":
            if event.get("phase") in PHASE_COLUMN:
                phase = event.get("phase")
        elif kind == "agent_started":
            entry = {"start": event, "index": index, "phase": phase, "finishes": [],
                     "agent_id": None, "uncertain": False}
            entries.append(entry)
            open_by_type.setdefault(event.get("agent_type"), []).append(entry)
        elif kind == "agent_finished":
            if is_phantom(event):
                continue
            agent_id = event.get("agent_id")
            if isinstance(agent_id, str) and agent_id and agent_id in by_id:
                by_id[agent_id]["finishes"].append((index, event))
                continue
            starts = open_by_type.get(event.get("agent_type"))
            if not starts:
                continue
            entry = starts.pop(0)
            entry["uncertain"] = len(starts) > 0
            entry["finishes"].append((index, event))
            if isinstance(agent_id, str) and agent_id:
                entry["agent_id"] = agent_id
                by_id[agent_id] = entry
    return entries


def last_answer(entry: dict):
    """The newest non-null answer of an entry's finishes, or None."""
    for _, finish in reversed(entry["finishes"]):
        if finish.get("answer") is not None:
            return finish.get("answer")
    return None


def agent_states(entries: list) -> None:
    """Add window_end, children and state to each entry, without reading files.

    An entry's window runs from its start to the next start of the same
    agent_type. Its children are starts whose parent_type is its agent_type,
    inside the window. State: running (no finish), waiting (finished, but a
    child is not done or finished after it), done.
    """
    next_same = {}
    for entry in reversed(entries):
        atype = entry["start"].get("agent_type")
        entry["window_end"] = next_same.get(atype)  # index of the next start, or None
        next_same[atype] = entry
    for entry in entries:
        nxt = entry["window_end"]
        entry["window_end"] = nxt["index"] if nxt else None
        entry["window_end_ts"] = nxt["start"].get("ts") if nxt else None
    # Children start after their parent, so walking backwards settles them first.
    for i in range(len(entries) - 1, -1, -1):
        entry = entries[i]
        atype = entry["start"].get("agent_type")
        end = entry["window_end"]
        children = []
        if atype:
            for child in entries[i + 1:]:
                if end is not None and child["index"] >= end:
                    break
                if child["start"].get("parent_type") == atype:
                    children.append(child)
        entry["children"] = children
        if not entry["finishes"]:
            entry["state"] = "running"
            continue
        last_finish = entry["finishes"][-1][0]
        waiting = any(c["state"] != "done" for c in children) or any(
            c["finishes"] and c["finishes"][-1][0] > last_finish for c in children)
        entry["state"] = "waiting" if waiting else "done"


def open_items(events: list, entries=None) -> dict:
    """Open agents and verify runs, and which finish closed which start.

    An agent is open while its state is running or waiting (agent_states).
    'pairs' maps id(start) to (latest finish, uncertain, last answer).
    """
    if entries is None:
        entries = agent_pairs(events)
        agent_states(entries)
    verify, pairs = {}, {}
    for entry in entries:
        if entry["finishes"]:
            pairs[id(entry["start"])] = (entry["finishes"][-1][1], entry["uncertain"],
                                         last_answer(entry))
    for event in events:
        kind = event.get("kind")
        if kind == "verify_started":
            verify[str(event.get("round"))] = event
        elif kind == "verify_finished":
            verify.pop(str(event.get("round")), None)
    still_open = [e["start"] for e in entries if e["state"] in ("running", "waiting")]
    return {"agents": still_open, "verify": list(verify.values()), "pairs": pairs}


def last_activity(repo: Path, state: dict, events: list):
    """The newest activity time (epoch seconds), or None."""
    times = [parse_ts(state.get("updated_at"))]
    times.extend(parse_ts(e.get("ts")) for e in events[-50:])
    try:
        for entry in (repo / ".verk" / "rounds").iterdir():
            times.append(mtime(entry / "verify.json"))
    except OSError:
        pass
    times.append(mtime(safe_path(repo, state.get("design_doc")) or repo / ".nonexistent"))
    times.append(mtime(safe_path(repo, state.get("decisions_file")) or repo / ".nonexistent"))
    times.append(mtime(repo / ".git" / "logs" / "HEAD"))
    times = [t for t in times if t is not None]
    return max(times) if times else None


def status(state, events: list, last, now: float, items=None) -> str:
    """The run's status word; the first rule that matches wins."""
    if state is None:
        return "missing"
    phase = state.get("phase")
    if phase == "stopped":
        return "stopped"
    if phase == "done":
        return "done"
    stall = state.get("stall")
    if stall and not (isinstance(stall, dict) and stall.get("reason") == "target"):
        return "stalled"
    if last is not None:
        idle = now - last
        if phase in UNATTENDED_PHASES:
            items = open_items(events) if items is None else items
            limit = SILENT_OPEN_S if (items["agents"] or items["verify"]) else SILENT_S
            if idle > limit:
                return "silent"
        elif phase in ATTENDED_PHASES and idle > SILENT_ATTENDED_S:
            return "silent"
    if phase in ATTENDED_PHASES:
        return "with_you"
    return "running"


# ---------------------------------------------------------------- columns

def item(label, value, na=False, href=None, mtime_=None) -> dict:
    return {"label": label, "value": value, "na": na, "href": safe_href(href),
            "mtime": iso(mtime_)}


def safe_href(url):
    if isinstance(url, str) and re.match(r"^https?://[^\s\"'<>]+$", url):
        return url
    return None


def counts_text(report) -> str:
    passed = failed = 0
    for check in report.get("checks") or []:
        if check.get("kind") == "manual" or check.get("counted") is False:
            continue
        if check.get("passed"):
            passed += 1
        else:
            failed += 1
    return f"{passed} passed, {failed} failed"


def stopped_column(repo: Path, state: dict, rounds: dict) -> int:
    verk_dir = repo / ".verk"
    if any(n >= 1 for n in rounds):
        return 5
    if state.get("freeze_commit"):
        return 4
    if (verk_dir / "egm" / "consolidated_review_report.md").exists():
        return 3
    doc = safe_path(repo, state.get("design_doc"))
    if doc is not None and doc.exists():
        return 2
    if (verk_dir / "egm" / "concepts_brief.md").exists():
        return 1
    return 0


def column_items(repo: Path, state: dict, rounds: dict, errors: list) -> list:
    verk_dir = repo / ".verk"
    empty = state.get("kind") == "empty"
    out = [[] for _ in COLUMNS]

    if empty:
        out[0].append(item("codebase summary", "not applicable", na=True))
        out[0].append(item("probe", "not applicable", na=True))
    else:
        summary_path = verk_dir / "codebase.md"
        out[0].append(item("codebase summary",
                           "present" if summary_path.exists() else "missing",
                           mtime_=mtime(summary_path)))
        probe = read_verify(repo, verk_dir / "probe" / "verify.json", errors)
        out[0].append(item("probe", counts_text(probe) if probe else "not run"))

    brief = verk_dir / "egm" / "concepts_brief.md"
    if brief.exists():
        out[1].append(item("brief", first_h1(brief) or "written", mtime_=mtime(brief)))
    else:
        out[1].append(item("brief", "not written"))

    doc = safe_path(repo, state.get("design_doc"))
    if doc is not None and doc.exists():
        out[2].append(item("design doc", first_h1(doc) or doc.name, mtime_=mtime(doc)))
    else:
        out[2].append(item("design doc", "not written"))
    decisions_text = read_text(safe_path(repo, state.get("decisions_file")))
    count = len(parse_decisions(decisions_text)) if decisions_text else 0
    out[2].append(item("decisions", str(count)))

    try:
        reports = sorted((verk_dir / "egm").glob("*_report.md"))
    except OSError:
        reports = []
    for report in reports:
        out[3].append(item(report.name, "written", mtime_=mtime(report)))
    consolidated = verk_dir / "egm" / "consolidated_review_report.md"
    out[3].append(item("consolidated report",
                       "present" if consolidated.exists() else "missing"))

    freeze = state.get("freeze_commit")
    out[4].append(item("freeze commit", str(freeze)[:7] if freeze else "not frozen"))
    if empty:
        out[4].append(item("baseline", "not applicable (empty repo)", na=True))
    else:
        base = rounds.get(0)
        out[4].append(item("baseline", counts_text(base) if base else "not run"))

    for n in sorted(r for r in rounds if r >= 1):
        out[5].append(item(f"round {n}", counts_text(rounds[n])))
    out[5].append(item("round", f"{state.get('round')} of {state.get('round_cap')}"))
    out[5].append(item("repeat count", str(state.get("repeat_count"))))
    out[5].append(item("mode", str(state.get("mode"))))

    pr_url = safe_href(state.get("pr_url"))
    out[6].append(item("pull request", pr_url or "not opened", href=pr_url))
    if is_evaluation(state):
        out[6].append(item("evaluation PR", "metric target missed"))
    return out


def is_evaluation(state: dict) -> bool:
    stall = state.get("stall")
    return isinstance(stall, dict) and stall.get("reason") == "target"


def columns(repo: Path, state, status_: str, rounds=None, errors=None) -> list:
    errors = [] if errors is None else errors
    state = state or {}
    rounds = read_rounds(repo, errors) if rounds is None else rounds
    phase = state.get("phase")
    items = column_items(repo, state, rounds, errors) if state else [[] for _ in COLUMNS]
    current, stopped_at = PHASE_COLUMN.get(phase), None
    if phase == "stopped":
        current = stopped_at = stopped_column(repo, state, rounds)
    empty = state.get("kind") == "empty"
    out = []
    for i, (cid, title, _) in enumerate(COLUMNS):
        if status_ == "missing" or (current is None and phase != "done"):
            look = "not_reached"
        elif phase == "done":
            look = "done"
        elif i < current:
            look = "done"
        elif i == current:
            look = "failed" if status_ == "stalled" else "in_progress"
        else:
            look = "not_reached"
        if i == 0 and empty and state and i != current:
            look = "na"
        out.append({
            "id": cid,
            "title": title,
            "look": look,
            "unattended": i >= 2,
            "stopped": i == stopped_at,
            "badge": "evaluation" if i == 6 and is_evaluation(state) else None,
            "items": items[i],
        })
    return out


def current_column(cols: list, phase):
    for col in cols:
        if col["stopped"] or col["look"] in ("in_progress", "failed"):
            return col["id"]
    return "06" if phase == "done" else None


# ---------------------------------------------------------------- stall, decisions, evidence

def stall_card(repo: Path, state: dict, errors=None):
    errors = [] if errors is None else errors
    stall = (state or {}).get("stall")
    if not stall:
        return None
    if not isinstance(stall, dict):
        stall = {"reason": str(stall), "detail": ""}
    reason = str(stall.get("reason") or "")
    if reason == "target":
        return None  # no question is asked; the run opens an evaluation PR
    detail = redact(stall.get("detail") or "", verk.TEXT_LIMITS["detail"])
    rnd = state.get("round")
    rounds_run = rnd - 1 if isinstance(rnd, int) and not isinstance(rnd, bool) else None
    failing = []
    if reason in ("repeat", "cap"):
        if rounds_run is not None and rounds_run >= 0:
            report = read_verify(repo, repo / ".verk" / "rounds" / str(rounds_run) / "verify.json",
                                 errors)
            for check in (report or {}).get("checks") or []:
                if check.get("passed") is False and check.get("counted") is not False:
                    failing.append({"id": str(check.get("id")),
                                    "first_error_line": redact(check.get("first_error_line") or "",
                                                               LINE_MAX)})
        listed = "; ".join(f"{f['id']}: {f['first_error_line']}" for f in failing)
        question = f"Stalled after {rounds_run} rounds. Failing: {listed or detail}"
    else:
        question = f"Stalled ({reason}): {detail}"
    return {"reason": reason, "detail": detail, "question": question,
            "choices": stall_choices(reason), "rounds_run": rounds_run, "failing": failing}


DECISION_HEAD_RE = re.compile(r"^##\s+D(\d+):\s*(.*)$")
DECISION_FIELD_RE = re.compile(r"^\s*[*-]\s+\*\*([^*]+?):?\*\*:?\s*(.*)$")
LINK_RE = re.compile(r"\[([^\]]+)\]\((https?://[^)\s]+)\)")


def source_rank(source) -> int:
    text = str(source or "").strip().strip("`").strip().lower()
    for i, name in enumerate(SOURCE_ORDER):
        if text == name or text.startswith(name):
            return i
    return len(SOURCE_ORDER)


def parse_decisions(text) -> list:
    """Decisions file entries, in the PR body's source order, then by D number.
    An entry that doesn't have the expected shape becomes {n, raw}."""
    entries = []
    for chunk in re.split(r"(?m)^(?=##\s)", text or ""):
        if not chunk.startswith("##"):
            continue  # the file's header
        lines = chunk.strip().splitlines()
        head = DECISION_HEAD_RE.match(lines[0])
        fields, last = {}, None
        for line in lines[1:]:
            found = DECISION_FIELD_RE.match(line)
            if found:
                last = found.group(1).strip().rstrip(":").lower()
                fields[last] = found.group(2).strip()
            elif last and line.strip() and line.startswith((" ", "\t")):
                fields[last] += " " + line.strip()
        if head and all(k in fields for k in ("chosen", "source", "why")):
            entries.append({
                "n": int(head.group(1)),
                "question": head.group(2).strip(),
                "chosen": fields["chosen"],
                "source": fields["source"],
                "why": fields["why"],
                "evidence": [{"title": t, "url": u}
                             for t, u in LINK_RE.findall(fields.get("evidence", ""))],
            })
        else:
            entries.append({"n": int(head.group(1)) if head else None,
                            "raw": verk.truncate(chunk.strip(), 2000)})

    def key(entry):
        rank = source_rank(entry["source"]) if "source" in entry else len(SOURCE_ORDER) + 1
        n = entry["n"] if entry["n"] is not None else 1 << 30
        return (rank, n)
    entries.sort(key=key)
    return entries


def result_word(check):
    if check is None:
        return None
    if check.get("known_failing"):
        return "known_failing"
    return "pass" if check.get("passed") else "fail"


def evidence(repo: Path, rounds=None, errors=None) -> dict:
    errors = [] if errors is None else errors
    rounds = read_rounds(repo, errors) if rounds is None else rounds
    base = rounds.get(0)
    later = [n for n in rounds if n >= 1]
    latest = rounds.get(max(later)) if later else None
    by_id_base = {c.get("id"): c for c in (base or {}).get("checks") or []}
    by_id_latest = {c.get("id"): c for c in (latest or {}).get("checks") or []}
    order = []
    for check in ((latest or {}).get("checks") or []) + ((base or {}).get("checks") or []):
        cid = check.get("id")
        if cid not in order and check.get("kind") != "manual":
            order.append(cid)
    checks = []
    for cid in order:
        b, l = by_id_base.get(cid), by_id_latest.get(cid)
        checks.append({"id": cid, "kind": (l or b or {}).get("kind"),
                       "base": result_word(b), "latest": result_word(l)})
    metrics = {}
    for n in sorted(rounds):
        for check in rounds[n].get("checks") or []:
            if check.get("kind") != "metric":
                continue
            m = metrics.setdefault(check.get("id"), {"id": check.get("id"), "target": None,
                                                     "by_round": []})
            m["by_round"].append({"round": n, "median": check.get("median")})
            if check.get("target_value") is not None:
                m["target"] = check.get("target_value")
    return {"checks": checks,
            "test_count": {"base": (base or {}).get("test_count"),
                           "latest": (latest or {}).get("test_count")},
            "metrics": list(metrics.values())}


# ---------------------------------------------------------------- snapshot

def ticker(events: list, items: dict) -> list:
    """The newest events, newest first, without turn_end or phantom finishes;
    agent starts carry their (probable) answer."""
    open_ids = {id(e) for e in items["agents"]}
    out = []
    for event in reversed(events):
        if event.get("kind") == "turn_end" or is_phantom(event):
            continue
        shown = dict(event)
        if event.get("kind") == "agent_started":
            shown["open"] = id(event) in open_ids
            pair = items["pairs"].get(id(event))
            shown["answer"] = pair[2] if pair else None
            shown["finished_ts"] = pair[0].get("ts") if pair else None
            shown["answer_uncertain"] = bool(pair and pair[1])
        out.append(shown)
        if len(out) >= EVENTS_SHOWN:
            break
    return out


def agent_key(entry: dict, ordinal: int) -> str:
    start = entry["start"]
    text = f"{start.get('ts')}\0{start.get('agent_type')}\0{ordinal}"
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:10]


def reviewer_files(egm_dir) -> list:
    """(phase, mtime, path) for each result file in egm_dir/reviewers/, oldest
    first. The directory is listed; no path is built from event data.
    Symlinks and other names are skipped."""
    found = []
    folder = Path(egm_dir) / "reviewers"
    try:
        names = os.listdir(folder)
    except OSError:
        return found
    for name in names:
        m = REVIEWER_FILE_RE.match(name)
        if not m:
            continue
        path = folder / name
        try:
            st = path.lstat()
        except OSError:
            continue
        if not stat.S_ISREG(st.st_mode):
            continue
        found.append((m.group(1), st.st_mtime, path))
    found.sort(key=lambda f: (f[1], f[2].name))
    return found


def reviewer_file_of(name: str, phase: str, reviewer: str) -> bool:
    """Whether a REVIEWER_FILE_RE name is <phase>-<reviewer>-<n>[-<m>].md for
    exactly this reviewer (the pattern's own groups can't tell
    egm-x-5-2.md from a reviewer named egm-x-5)."""
    prefix = f"{phase}-{reviewer}-"
    return name.startswith(prefix) and re.fullmatch(r"\d+(?:-\d+)?\.md",
                                                    name[len(prefix):]) is not None


def read_result_file(path: Path):
    try:
        with open(path, "rb") as fh:
            data = fh.read(RESULT_READ_MAX + 1)
    except OSError:
        return None, False
    cut = len(data) > RESULT_READ_MAX
    text = redact(data[:RESULT_READ_MAX].decode("utf-8", errors="replace"))
    if len(text) > RESULT_MAX:
        cut = True
    return verk.truncate(text, RESULT_MAX), cut


def agent_list(entries: list, egm_dir) -> dict:
    """The run payload's agents field, from agent_pairs() entries that went
    through agent_states()."""
    files = None
    ordinals = {}
    items = []
    for entry in entries:
        start = entry["start"]
        atype = start.get("agent_type")
        slot = (start.get("ts"), atype)
        ordinal = ordinals.get(slot, 0)
        ordinals[slot] = ordinal + 1
        result, source, result_file, excerpt = None, None, None, False
        if isinstance(atype, str) and REVIEWER_TYPE_RE.match(atype) and entry["phase"]:
            if files is None:
                files = reviewer_files(egm_dir)
            begin = parse_ts(start.get("ts"))
            end = parse_ts(entry.get("window_end_ts"))
            for phase, when, path in files:
                if phase != entry["phase"] or not reviewer_file_of(
                        path.name, phase, atype[len("egm:"):]):
                    continue
                if begin is None or when < begin or (end is not None and when >= end):
                    continue
                text, cut = read_result_file(path)
                if text is None:
                    continue
                result, source, result_file, excerpt = text, "file", path.name, cut
                break
        if source is None:
            answer = last_answer(entry)
            if answer is not None:
                result, source = str(answer), "answer"
                excerpt = result.endswith("\u2026")
        children = entry["children"]
        items.append({
            "key": agent_key(entry, ordinal),
            "agent_type": atype,
            "description": start.get("description"),
            "prompt": start.get("prompt"),
            "phase": entry["phase"],
            "parent_type": start.get("parent_type"),
            "state": entry["state"],
            "started_at": start.get("ts"),
            "finished_at": entry["finishes"][-1][1].get("ts") if entry["finishes"] else None,
            "result": result,
            "result_source": source,
            "result_file": result_file,
            "excerpt": excerpt,
            "uncertain": entry["uncertain"],
            "children": {"started": len(children),
                         "done": sum(1 for c in children if c["state"] == "done")},
        })
    truncated = len(items) > AGENTS_MAX
    return {"items": items[-AGENTS_MAX:], "truncated": truncated}


def snapshot(repo, now: float, entry=None, agents=True) -> dict:
    """Everything the page shows about one run, from its files only. The
    agent list (and its file reads) is left out when agents is false."""
    repo = Path(repo)
    entry = entry or {}
    errors = []
    state_path = repo / ".verk" / "state.json"
    present = state_path.exists()
    state = None
    if present:
        raw = read_json(repo, state_path, errors)
        state = verk.backfill(raw) if raw is not None else {}
    s = state or {}
    events = read_events(repo) if present else []
    rounds = read_rounds(repo, errors) if present else {}
    last = last_activity(repo, s, events) if present else None
    entries = agent_pairs(events)
    agent_states(entries)
    items = open_items(events, entries)
    status_ = status(state, events, last, now, items)
    cols = columns(repo, state, status_, rounds=rounds, errors=errors)
    decisions_text = read_text(safe_path(repo, s.get("decisions_file"))) if present else None
    run_id = s.get("run_id") or entry.get("run_id")
    started = s.get("started_at") or entry.get("started_at")
    snap = {
        "api": API,
        "id": run_id,
        "repo": str(repo),
        "repo_name": repo.name,
        "slug": s.get("slug") or entry.get("slug"),
        "run_id": run_id,
        "phase": s.get("phase"),
        "status": status_,
        "kind": s.get("kind"),
        "mode": s.get("mode"),
        "round": s.get("round"),
        "round_cap": s.get("round_cap"),
        "repeat_count": s.get("repeat_count"),
        "started_at": started,
        "updated_at": s.get("updated_at"),
        "finished_at": s.get("finished_at"),
        "last_activity": iso(last),
        "pr_url": safe_href(s.get("pr_url")),
        "evaluation": is_evaluation(s),
        "errors": errors,
        "open_agents": len(items["agents"]),
        "open_verify": len(items["verify"]),
        "columns": cols,
        "stall": stall_card(repo, s, errors) if present else None,
        "decisions": parse_decisions(decisions_text) if decisions_text else [],
        "evidence": evidence(repo, rounds=rounds, errors=errors),
        "events": ticker(events, items),
    }
    if agents:
        snap["agents"] = agent_list(entries, repo / ".verk" / "egm")
    return snap


def summary(snap: dict) -> dict:
    """A run as the dashboard lists it."""
    out = {k: v for k, v in snap.items()
           if k not in ("columns", "decisions", "evidence", "events", "agents")}
    out["current_column"] = current_column(snap.get("columns") or [], snap.get("phase"))
    return out


def visible_runs(home, now: float) -> list:
    """(entry, repo) for each index entry the dashboard shows."""
    out = []
    for entry in read_index(home):
        repo = Path(entry["repo"])
        state_path = repo / ".verk" / "state.json"
        if not state_path.exists():
            registered = parse_ts(entry.get("registered_at"))
            if registered is not None and now - registered <= MISSING_KEEP_S:
                out.append((entry, repo))  # shown as missing
            continue
        try:
            state_id = json.loads(state_path.read_text()).get("run_id")
        except (OSError, ValueError, AttributeError):
            out.append((entry, repo))  # a broken state file is shown with an error
            continue
        if state_id != entry["run_id"]:
            continue  # the repo started a new run; this one is in .verk/old/
        out.append((entry, repo))
    return out


# ---------------------------------------------------------------- containers

_discovery_lock = threading.Lock()
_discovery = {"at": None, "value": []}


def reset_discovery() -> None:
    with _discovery_lock:
        _discovery["at"] = None
        _discovery["value"] = []


def _docker(docker: str, *args) -> "str | None":
    try:
        proc = subprocess.run([docker, *args], capture_output=True, text=True,
                              timeout=DOCKER_TIMEOUT_S, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return None
    return proc.stdout if proc.returncode == 0 else None


def _find_containers(docker: str) -> list:
    names = _docker(docker, "ps", "--filter", "name=^verk-", "--format", "{{.Names}}")
    found = []
    for name in (names or "").split():
        if not CONTAINER_NAME_RE.match(name):
            continue
        port = None
        mapping = _docker(docker, "port", name, "7319/tcp") or ""
        for line in mapping.splitlines():
            m = re.search(r":(\d+)\s*$", line.strip())
            if m:
                port = int(m.group(1))
                if line.startswith("127.0.0.1"):
                    break
        found.append({"name": name, "port": port})
    return found


def discover_containers() -> list:
    """Running verk containers and their published live port (host only)."""
    if os.environ.get("VERK_CONTAINER") == "1":
        return []
    docker = shutil.which("docker")
    if not docker:
        return []
    with _discovery_lock:
        at = _discovery["at"]
        if at is not None and time.monotonic() - at < DISCOVERY_TTL_S:
            return list(_discovery["value"])
        value = _find_containers(docker)
        _discovery["at"] = time.monotonic()
        _discovery["value"] = value
        return list(value)


_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def fetch_json(port: int, path: str, timeout=CONTAINER_TIMEOUT_S):
    """GET http://127.0.0.1:<port><path> as an untrusted JSON object, or None."""
    try:
        with _OPENER.open(f"http://127.0.0.1:{port}{path}", timeout=timeout) as resp:
            body = resp.read(CONTAINER_MAX_BYTES + 1)
    except (OSError, ValueError, urllib.error.URLError, http.client.HTTPException):
        return None
    if len(body) > CONTAINER_MAX_BYTES:
        return None
    try:
        value = json.loads(body.decode("utf-8"))
    except ValueError:
        return None
    return value if isinstance(value, dict) else None


def container_runs() -> tuple:
    runs, states = [], []
    for c in discover_containers():
        name = c["name"]
        if c["port"] is None:
            states.append({"name": name, "state": "no_port"})
            continue
        data = fetch_json(c["port"], "/api/runs")
        if data is None or not isinstance(data.get("runs"), list):
            states.append({"name": name, "state": "unreachable"})
            continue
        states.append({"name": name, "state": "ok"})
        for run in data["runs"]:
            if not isinstance(run, dict) or not RUN_ID_RE.match(str(run.get("id") or "")):
                continue
            run = dict(run, id=f"c-{name}~{run['id']}", where=name)
            runs.append(run)
    return runs, states


def container_run(name: str, run_id: str):
    for c in discover_containers():
        if c["name"] == name and c["port"] is not None:
            data = fetch_json(c["port"], f"/api/runs/{run_id}")
            if data is None or data.get("id") != run_id:
                return None
            return dict(data, id=f"c-{name}~{run_id}", where=name)
    return None


# ---------------------------------------------------------------- server

def runs_payload(home, now: float) -> dict:
    runs = [dict(summary(snapshot(repo, now, entry, agents=False)), where="local")
            for entry, repo in visible_runs(home, now)]
    more, containers = container_runs()
    runs.extend(more)
    runs.sort(key=lambda r: (str(r.get("last_activity") or ""), str(r.get("id"))), reverse=True)
    return {"api": API, "runs": runs, "containers": containers}


def run_payload(home, run_id: str, now: float):
    if RUN_ID_RE.match(run_id):
        for entry, repo in visible_runs(home, now):
            if entry["run_id"] == run_id:
                return dict(snapshot(repo, now, entry), where="local")
        return None
    m = CONTAINER_RUN_RE.match(run_id)
    if m:
        return container_run(m.group(1), m.group(2))
    return None


def host_allowed(host) -> bool:
    if not host:
        return False
    host = host.strip().lower()
    if host.startswith("["):
        end = host.find("]")
        if end < 0:
            return False
        name, rest = host[:end + 1], host[end + 1:]
    else:
        name, _, port = host.partition(":")
        rest = ":" + port if port else ""
    if rest and not re.match(r"^:\d{1,5}$", rest):
        return False
    return name in LOOPBACK_NAMES


def asset_path(url_path: str):
    """The file in ASSETS that /assets/<name> names, or None. The name must
    match ASSET_RE both raw and unquoted, and the file must sit directly in
    ASSETS."""
    prefix = "/assets/"
    if not isinstance(url_path, str) or not url_path.startswith(prefix):
        return None
    raw = url_path[len(prefix):]
    name = urllib.parse.unquote(raw)
    for candidate in (raw, name):
        if not ASSET_RE.match(candidate) or ".." in candidate or "/" in candidate:
            return None
    base = ASSETS.resolve()
    try:
        path = (ASSETS / name).resolve()
    except (OSError, RuntimeError):
        return None
    if path.parent != base or not path.is_file():
        return None
    return path


def asset_type(path: Path) -> str:
    return ASSET_TYPES[path.suffix.lstrip(".")]


def etag_for(body: bytes) -> str:
    return '"' + hashlib.sha256(body).hexdigest()[:32] + '"'


def etag_matches(header, etag: str) -> bool:
    if not header:
        return False
    for tag in header.split(","):
        tag = tag.strip()
        if tag.startswith("W/"):
            tag = tag[2:]
        if tag == etag or tag == "*":
            return True
    return False


class Handler(http.server.BaseHTTPRequestHandler):
    server_version = "verk-live"
    sys_version = ""
    protocol_version = "HTTP/1.0"

    def log_message(self, fmt, *args):  # noqa: D401 - keep the log quiet
        return

    def _headers(self, code: int, ctype=None, length=None, etag=None):
        self.send_response(code)
        if ctype:
            self.send_header("Content-Type", ctype)
        if length is not None:
            self.send_header("Content-Length", str(length))
        if etag:
            self.send_header("ETag", etag)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy", CSP)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")

    def _send(self, code: int, body: bytes, ctype: str, etag=None, extra=None):
        self._headers(code, ctype, len(body), etag)
        for key, value in (extra or {}).items():
            self.send_header(key, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, code: int, value, extra=None):
        body = json.dumps(value, sort_keys=True, ensure_ascii=False).encode("utf-8")
        etag = etag_for(body)
        if code == 200 and etag_matches(self.headers.get("If-None-Match"), etag):
            self._headers(304, etag=etag)
            self.end_headers()
            return
        self._send(code, body, "application/json; charset=utf-8", etag, extra)

    def _refuse(self) -> bool:
        if host_allowed(self.headers.get("Host")):
            return False
        self._json(403, {"error": "forbidden host"})
        return True

    def do_GET(self):  # noqa: N802
        if self._refuse():
            return
        path = urllib.parse.urlsplit(self.path).path
        home, now = self.server.home, time.time()
        try:
            if path in ("/", "/index.html"):
                self._send(200, PAGE.read_bytes(), "text/html; charset=utf-8")
            elif path.startswith("/assets/"):
                found = asset_path(path)
                body = None
                if found is not None:
                    try:
                        body = found.read_bytes()
                    except OSError:
                        body = None
                if body is None:
                    self._json(404, {"error": "not found"})
                else:
                    self._send(200, body, asset_type(found))
            elif path == "/api/health":
                self._json(200, {"app": APP, "version": self.server.version, "api": API,
                                 "pid": os.getpid()})
            elif path == "/api/runs":
                self._json(200, runs_payload(home, now))
            elif path.startswith("/api/runs/"):
                run_id = urllib.parse.unquote(path[len("/api/runs/"):])
                snap = run_payload(home, run_id, now)
                if snap is None:
                    self._json(404, {"error": "no such run"})
                else:
                    self._json(200, snap)
            else:
                self._json(404, {"error": "not found"})
        except (BrokenPipeError, ConnectionResetError):
            return

    def _not_allowed(self):
        if self._refuse():
            return
        self._json(405, {"error": "only GET is allowed"}, extra={"Allow": "GET"})

    do_POST = do_PUT = do_DELETE = do_PATCH = do_HEAD = do_OPTIONS = _not_allowed  # noqa: N815


class LiveServer(http.server.ThreadingHTTPServer):
    daemon_threads = True


def make_server(host: str, port: int, home) -> LiveServer:
    server = LiveServer((host, port), Handler)
    server.home = Path(home)
    server.version = plugin_version()
    return server


# ---------------------------------------------------------------- build stamp

def source_files(web_dir) -> list:
    """The web/ source files the build stamp hashes, as (relative posix path,
    Path), sorted. Paths with a part starting with '.' or named node_modules
    are skipped."""
    web_dir = Path(web_dir)
    candidates = []
    src = web_dir / "src"
    if src.is_dir():
        candidates.extend(p for p in src.rglob("*"))
    candidates.extend(web_dir / name for name in WEB_SOURCE_FILES)
    candidates.extend(web_dir.glob("tsconfig*.json"))
    out = {}
    for path in candidates:
        if not path.is_file():
            continue
        relative = path.relative_to(web_dir)
        if any(part.startswith(".") or part == "node_modules" for part in relative.parts):
            continue
        out[relative.as_posix()] = path
    return sorted(out.items())


def source_hash(web_dir) -> str:
    """SHA-256 over each source file's relative path and bytes (CRLF as LF)."""
    digest = hashlib.sha256()
    for name, path in source_files(web_dir):
        digest.update(name.encode("utf-8") + b"\0")
        digest.update(path.read_bytes().replace(b"\r\n", b"\n") + b"\0")
    return digest.hexdigest()


def built_files(assets_dir=None) -> list:
    """Every file under the assets folder, as 'assets/<name>', sorted."""
    assets_dir = Path(assets_dir or ASSETS)
    try:
        paths = [p for p in assets_dir.rglob("*") if p.is_file()]
    except OSError:
        return []
    return sorted("assets/" + p.relative_to(assets_dir).as_posix() for p in paths)


def write_stamp(web_dir=None, assets_dir=None, stamp=None) -> str:
    """Write build.json for the current web/ source and built assets; returns
    the source hash. `npm run build` calls this after `vite build`."""
    value = source_hash(web_dir or WEB)
    body = {"source_sha256": value, "files": built_files(assets_dir)}
    path = Path(stamp or STAMP)
    atomic_write(path, json.dumps(body, indent=2, sort_keys=True) + "\n")
    os.chmod(path, 0o644)
    return value


# ---------------------------------------------------------------- lifecycle

def live_json_path() -> Path:
    return verk_home() / "live.json"


def read_live_json():
    try:
        value = json.loads(live_json_path().read_text())
    except (OSError, ValueError):
        return None
    return value if isinstance(value, dict) else None


def port_open(port: int) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=HEALTH_TIMEOUT_S):
            return True
    except OSError:
        return False


def probe(port) -> tuple:
    """('free', None), ('verk', health) or ('other', None) for a local port."""
    if not isinstance(port, int) or isinstance(port, bool) or not 0 < port < 65536:
        return "free", None
    if not port_open(port):
        return "free", None
    health = fetch_json(port, "/api/health", timeout=HEALTH_TIMEOUT_S)
    if health and health.get("app") == APP:
        return "verk", health
    return "other", None


def wait_port_free(port: int, seconds: float) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if not port_open(port):
            return True
        time.sleep(0.05)
    return not port_open(port)


def print_line(value: dict) -> None:
    print(json.dumps(value), flush=True)


def serve(port: int) -> int:
    host = "0.0.0.0" if os.environ.get("VERK_CONTAINER") == "1" else "127.0.0.1"
    try:
        server = make_server(host, port, verk_home())
    except OSError as exc:
        if exc.errno == errno.EADDRINUSE:
            raise LiveError(f"port {port} is in use by another program; pass --port")
        raise LiveError(f"can't listen on {host}:{port}: {exc}")
    actual = server.server_address[1]
    info = {"port": actual, "pid": os.getpid(), "version": server.version, "host": host}
    try:
        atomic_write(live_json_path(), json.dumps(info, sort_keys=True) + "\n")
    except OSError as exc:
        server.server_close()
        raise LiveError(f"can't write {live_json_path()}: {exc}")
    print_line(dict({"url": f"http://127.0.0.1:{actual}"}, **info, reused=False))

    def on_term(signum, frame):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, on_term)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


def start(port: int) -> int:
    version = plugin_version()
    if port != 0:
        kind, health = probe(port)
        if kind == "verk":
            pid = health.get("pid")
            if health.get("version") == version:
                print_line({"url": f"http://127.0.0.1:{port}", "pid": pid, "reused": True})
                return 0
            live = read_live_json()
            if not live or live.get("pid") != pid or not isinstance(pid, int):
                raise LiveError(f"an older verk live server (pid {pid}) holds port {port}; "
                                "stop it or pass --port")
            try:
                os.kill(pid, signal.SIGTERM)
            except OSError:
                pass
            wait_port_free(port, PORT_FREE_WAIT_S)
        elif kind == "other":
            raise LiveError(f"port {port} is in use by another program; pass --port")
    home = verk_home()
    home.mkdir(parents=True, exist_ok=True)
    log_path = home / "live.log"
    with open(log_path, "ab") as log:
        child = subprocess.Popen(
            [sys.executable, str(VERK_SCRIPT), "live", "--foreground", "--port", str(port)],
            stdin=subprocess.DEVNULL, stdout=log, stderr=log, cwd="/",
            start_new_session=True, close_fds=True)
    deadline = time.monotonic() + START_WAIT_S
    while time.monotonic() < deadline:
        live = read_live_json()
        if live and live.get("pid") == child.pid:
            print_line({"url": f"http://127.0.0.1:{live.get('port')}", "pid": child.pid,
                        "reused": False})
            return 0
        if child.poll() is not None:
            break
        time.sleep(0.05)
    if child.poll() is None:
        child.terminate()
    last = ""
    try:
        lines = [l for l in log_path.read_text(errors="replace").splitlines() if l.strip()]
        last = lines[-1] if lines else ""
    except OSError:
        pass
    raise LiveError(f"the live server did not start ({last or 'no output'}); see {log_path}")


def stop() -> int:
    live = read_live_json()
    if live:
        port, pid = live.get("port"), live.get("pid")
        kind, health = probe(port)
        if kind == "verk" and isinstance(pid, int) and health.get("pid") == pid:
            try:
                os.kill(pid, signal.SIGTERM)
            except OSError:
                pass
            wait_port_free(port, PORT_FREE_WAIT_S)
            print("stopped")
            return 0
    print("not-running")
    return 0


def main(args) -> int:
    try:
        port = args.port
        if not 0 <= port <= 65535:
            raise LiveError("--port must be from 0 to 65535")
        if args.action == "stop":
            return stop()
        if args.action == "stamp":
            print(write_stamp())
            return 0
        if args.foreground:
            return serve(port)
        return start(port)
    except LiveError as exc:
        print(f"verk: {exc}", file=sys.stderr)
        return 1
