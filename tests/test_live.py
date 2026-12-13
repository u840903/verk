"""Tests for the live view: state v3, run index, event log, hooks, snapshot,
server and lifecycle. Run: python3 -m unittest discover -s tests -p 'test_live.py'

No test touches the real ~/.verk (VERK_HOME points to a temp folder) or a
real docker (PATH never contains one, except the fake in FederationTest).
"""
from __future__ import annotations

import http.client
import http.server
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

# Importable both as test_live (discover -s tests) and as tests.test_live.
sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_verk import SCRIPT, RepoTest, sh  # noqa: E402

SCRIPTS = SCRIPT.parent
sys.path.insert(0, str(SCRIPTS))

import verk  # noqa: E402
import verk_live  # noqa: E402

ROOT = SCRIPTS.parent


def read_events(repo: Path) -> list:
    path = repo / ".verk" / "events.jsonl"
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


class LiveRepoTest(RepoTest):
    def events(self, kind=None):
        found = read_events(self.repo)
        return [e for e in found if kind is None or e["kind"] == kind]

    def index_files(self):
        runs = self.home / "runs"
        return sorted(runs.glob("*.json")) if runs.exists() else []


# ---------------------------------------------------------------- state v3

class StateV3Test(LiveRepoTest):
    def test_init_fields(self):
        self.init_state()
        s = self.state()
        self.assertEqual(s["version"], 3)
        self.assertRegex(s["run_id"], r"^[a-f0-9]{12}$")
        self.assertRegex(s["started_at"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
        self.assertIsNotNone(s["updated_at"])
        self.assertIsNone(s["finished_at"])
        self.assertIsNone(s["pr_url"])
        self.assertIsNone(s["session_id"])

    def test_init_takes_session_from_env(self):
        subprocess.run([sys.executable, str(SCRIPT), "state", "init", "--slug", "demo",
                        "--base-branch", "main", "--egm-root", "/egm", "--egm-version", "0.2.0"],
                       cwd=self.repo, env=self.env(CLAUDE_CODE_SESSION_ID="sess-1"),
                       check=True, capture_output=True)
        self.assertEqual(self.state()["session_id"], "sess-1")

    def test_v2_backfill(self):
        self.init_state()
        old = self.state()
        for key in ("run_id", "started_at", "updated_at", "finished_at", "pr_url"):
            del old[key]
        old["version"] = 2
        (self.repo / ".verk/state.json").write_text(json.dumps(old))
        s = json.loads(self.out("state", "get"))
        self.assertIsNone(s["run_id"])
        self.assertIsNone(s["pr_url"])
        self.assertEqual(s["version"], 2)  # get never saves
        self.run_verk("state", "set", "phase=draft")
        s = self.state()
        self.assertEqual(s["version"], 3)
        self.assertIsNone(s["run_id"])  # no id is invented on load
        self.assertIsNotNone(s["updated_at"])

    def test_finished_at_on_done_and_stop(self):
        self.init_state()
        self.run_verk("state", "set", "phase=done")
        self.assertIsNotNone(self.state()["finished_at"])
        self.init_state()
        self.assertIsNone(self.state()["finished_at"])
        self.run_verk("state", "answer-stall", "stop")
        s = self.state()
        self.assertEqual(s["phase"], "stopped")
        self.assertIsNotNone(s["finished_at"])

    def test_set_pr(self):
        self.init_state()
        self.run_verk("state", "set-pr", "https://github.com/o/r/pull/7")
        self.assertEqual(self.state()["pr_url"], "https://github.com/o/r/pull/7")
        ev = self.events("pr_opened")
        self.assertEqual(ev[-1]["url"], "https://github.com/o/r/pull/7")

    def test_set_session_gives_old_run_an_id(self):
        self.init_state()
        old = self.state()
        old["run_id"] = None
        old["started_at"] = None
        (self.repo / ".verk/state.json").write_text(json.dumps(old))
        for f in self.index_files():
            f.unlink()
        self.run_verk("state", "set-session", "s1")
        s = self.state()
        self.assertRegex(s["run_id"], r"^[a-f0-9]{12}$")
        self.assertIsNotNone(s["started_at"])
        self.assertEqual([f.stem for f in self.index_files()], [s["run_id"]])


class ArchiveTest(LiveRepoTest):
    def test_second_init_archives(self):
        self.init_state(slug="first")
        first = self.state()["run_id"]
        (self.repo / ".verk/codebase.md").write_text("# x\n")
        (self.repo / ".verk/rounds/1").mkdir(parents=True)
        (self.repo / ".verk/rounds/1/verify.json").write_text("{}")
        self.init_state(slug="second")
        old = list((self.repo / ".verk/old").iterdir())
        self.assertEqual(len(old), 1)
        self.assertRegex(old[0].name, r"^\d{8}T\d{6}Z(-\d+)?$")
        archived = json.loads((old[0] / "state.json").read_text())
        self.assertEqual(archived["run_id"], first)
        self.assertTrue((old[0] / "codebase.md").exists())
        self.assertTrue((old[0] / "rounds/1/verify.json").exists())
        self.assertFalse((self.repo / ".verk/codebase.md").exists())
        self.assertEqual(self.state()["slug"], "second")
        # The new run's log starts fresh.
        self.assertEqual([e["kind"] for e in self.events()], ["run_started", "phase"])

    def test_third_init_same_second_gets_suffix(self):
        for slug in ("a", "b", "c"):
            self.init_state(slug=slug)
        names = sorted(p.name for p in (self.repo / ".verk/old").iterdir())
        self.assertEqual(len(names), 2)
        # Both archives keep their state; neither was nested in the other.
        for name in names:
            self.assertTrue((self.repo / ".verk/old" / name / "state.json").exists())
            self.assertFalse((self.repo / ".verk/old" / name / "old").exists())


class RunIndexTest(LiveRepoTest):
    def test_init_and_session_write_one_file(self):
        self.init_state()
        files = self.index_files()
        self.assertEqual(len(files), 1)
        entry = json.loads(files[0].read_text())
        s = self.state()
        self.assertEqual(entry["run_id"], s["run_id"])
        self.assertEqual(entry["repo"], os.path.realpath(self.repo))
        self.assertEqual(entry["slug"], "demo")
        self.assertEqual(entry["v"], 1)
        first = entry["registered_at"]
        self.run_verk("state", "set-session", "s1")
        files = self.index_files()
        self.assertEqual(len(files), 1)  # re-registering overwrites
        self.assertGreaterEqual(json.loads(files[0].read_text())["registered_at"], first)

    def test_prune_to_200(self):
        runs = self.home / "runs"
        runs.mkdir(parents=True)
        for i in range(205):
            (runs / f"{i:012x}.json").write_text(json.dumps(
                {"v": 1, "run_id": f"{i:012x}", "registered_at": f"2020-01-01T00:{i // 60:02d}:{i % 60:02d}Z"}))
        self.init_state()
        files = self.index_files()
        self.assertEqual(len(files), 200)
        names = {f.stem for f in files}
        self.assertIn(self.state()["run_id"], names)
        for i in range(6):  # the six oldest went
            self.assertNotIn(f"{i:012x}", names)

    def test_unwritable_home_still_exits_0(self):
        blocker = Path(self.tmp.name) / "file-not-dir"
        blocker.write_text("x")
        proc = subprocess.run([sys.executable, str(SCRIPT), "state", "init", "--slug", "demo",
                               "--base-branch", "main", "--egm-root", "/egm", "--egm-version", "0"],
                              cwd=self.repo, env=self.env(VERK_HOME=str(blocker / "home")),
                              capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("warning", proc.stderr)
        self.assertEqual(self.state()["slug"], "demo")


# ---------------------------------------------------------------- events

class EventsTest(LiveRepoTest):
    def test_state_commands_write_their_kinds(self):
        self.commit("README.md")
        self.init_state()
        self.run_verk("state", "set-session", "s1")
        self.run_verk("state", "set", "phase=draft")
        self.run_verk("state", "set-freeze")
        self.run_verk("state", "set-stall", "refused", "rm -rf")
        self.run_verk("state", "answer-stall", "retry")
        self.run_verk("state", "answer-stall", "stop")
        kinds = [e["kind"] for e in self.events()]
        self.assertEqual(kinds, ["run_started", "phase", "session", "phase", "freeze",
                                 "stall_raised", "stall_answered", "stall_answered", "phase"])
        ev = self.events()
        self.assertEqual(ev[0]["summary"], "run started: demo")
        self.assertEqual(ev[1]["phase"], "preflight")
        self.assertEqual(ev[3]["summary"], "phase: draft")
        self.assertTrue(ev[4]["summary"].startswith("design frozen at "))
        self.assertEqual(len(ev[4]["commit"]), 40)
        self.assertEqual((ev[5]["reason"], ev[5]["detail"]), ("refused", "rm -rf"))
        self.assertEqual(ev[-1]["phase"], "stopped")
        for e in ev:
            self.assertEqual((e["v"], e["source"]), (1, "verk"))
        # Session is read from state: null before set-session, s1 after.
        self.assertIsNone(ev[0]["session"])
        self.assertEqual(ev[-1]["session"], "s1")

    def test_verify_logs_each_check_once(self):
        self.init_state()
        self.write_doc([{"id": "tests", "command": "true"},
                        {"id": "bad", "command": "echo boom >&2; exit 1"},
                        {"id": "lat", "command": "echo ms=3",
                         "metric": {"regex": "ms=(\\d+)", "goal": "lower", "target": 5, "runs": 3}},
                        {"id": "look", "manual": "look at it"}])
        self.out("verify", ".verk/rounds/1/verify.json")
        kinds = [e["kind"] for e in self.events()][2:]
        self.assertEqual(kinds, ["verify_started"] + ["check_started", "check_finished"] * 3
                         + ["verify_finished"])
        fin = self.events("check_finished")
        self.assertEqual([(e["check"], e["passed"]) for e in fin],
                         [("tests", True), ("bad", False), ("lat", True)])
        self.assertEqual(fin[1]["summary"], "check bad failed: boom")
        self.assertEqual(fin[1]["first_error_line"], "boom")
        self.assertEqual(self.events("verify_finished")[0]["summary"], "verify round 1 failed")
        self.assertEqual(self.events("verify_started")[0]["round"], 1)

    def test_probe_logs_after_init(self):
        self.init_state()
        plan = self.repo / "probe.json"
        plan.write_text(json.dumps({"checks": [{"id": "build", "command": "true"}]}))
        self.out("verify", "--plan", str(plan), ".verk/probe/verify.json")
        self.assertEqual(self.events("verify_started")[0]["round"], "probe")
        self.assertEqual(self.events("verify_finished")[0]["summary"], "verify round probe passed")

    def test_stall_command_logs_raise(self):
        self.init_state()
        report = self.repo / ".verk" / "r.json"
        report.write_text(json.dumps({"round": 1, "doc_unchanged": True, "test_count": None,
                                      "checks": [{"id": "tests", "passed": False, "exit_code": 1,
                                                  "first_error_line": "x"}]}))
        for _ in range(3):
            self.out("stall", str(report))
        raised = self.events("stall_raised")
        self.assertEqual(len(raised), 1)
        self.assertEqual(raised[0]["reason"], "repeat")

    def test_verify_report_written_atomically(self):
        self.init_state()
        self.write_doc([{"id": "tests", "command": "true"}])
        self.out("verify", ".verk/rounds/1/verify.json")
        leftovers = [p.name for p in (self.repo / ".verk/rounds/1").iterdir()]
        self.assertEqual(leftovers, ["verify.json"])

    def test_no_state_no_event_no_verk_dir(self):
        verk.append_event(self.repo, "phase", "phase: x", phase="x")
        self.assertFalse((self.repo / ".verk").exists())
        plan = self.repo / "probe.json"
        plan.write_text(json.dumps({"checks": [{"id": "build", "command": "true"}]}))
        self.out("verify", "--plan", str(plan), "out.json")
        self.assertFalse((self.repo / ".verk").exists())


class EventWriterTest(unittest.TestCase):
    """append_event and redact, called in-process on a temp repo."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = Path(self.tmp.name)
        (self.repo / ".verk").mkdir()
        (self.repo / ".verk/state.json").write_text(json.dumps({"session_id": "s1"}))

    def tearDown(self):
        self.tmp.cleanup()

    def test_rotation_at_1mb(self):
        path = self.repo / ".verk/events.jsonl"
        path.write_text("x" * (1024 * 1024) + "\n")
        verk.append_event(self.repo, "phase", "phase: draft", phase="draft")
        self.assertEqual((self.repo / ".verk/events.1.jsonl").stat().st_size, 1024 * 1024 + 1)
        self.assertEqual([e["kind"] for e in read_events(self.repo)], ["phase"])

    def test_torn_last_line_skipped(self):
        verk.append_event(self.repo, "phase", "phase: draft", phase="draft")
        with open(self.repo / ".verk/events.jsonl", "a") as fh:
            fh.write('{"v": 1, "kind": "pha')
        events = verk_live.read_events(self.repo, None)
        self.assertEqual([e["kind"] for e in events], ["phase"])

    def test_non_ascii_excerpts_fit_4096_bytes(self):
        verk.append_event(self.repo, "agent_started", "agent started: " + "é" * 300, source="hook",
                          agent_type="Explore", parent_type=None, description="ü" * 300,
                          prompt="\U0001F600" * 2000, answer="漢" * 2000)
        line = (self.repo / ".verk/events.jsonl").read_bytes()
        self.assertLessEqual(len(line), 4096)
        event = json.loads(line)
        self.assertEqual(len(event["description"]), 120)
        self.assertLessEqual(len(event["prompt"]), 600)
        self.assertLessEqual(len(event["summary"]), 160)
        self.assertTrue(event["summary"].endswith("\u2026"))

    def test_redaction(self):
        sha = "0123456789abcdef0123456789abcdef01234567"
        text = ("push with ghp_" + "a1B2" * 6 + " and sk-ant-api03-XYZ_secret-1 "
                "then token=hunter2 Authorization: Bearer abc.def password: pw123 "
                "key AKIA" + "ABCDEFGHIJKLMNOP" + " blob " + "Zm9vYmFy" * 5 + "1 at " + sha)
        out = verk.redact(text)
        for secret in ("ghp_", "sk-ant-", "hunter2", "abc.def", "pw123", "AKIA", "Zm9vYmFy"):
            self.assertNotIn(secret, out)
        self.assertIn(sha, out)
        self.assertIn("token=[redacted]", out)
        self.assertEqual(verk.redact("x" * 50, 10), "x" * 9 + "\u2026")

    def test_secrets_redacted_in_written_events(self):
        verk.append_event(self.repo, "stall_raised", "stalled: script:gh",
                          reason="script:gh", detail="gh failed: token=ghp_" + "Q" * 30)
        event = read_events(self.repo)[0]
        self.assertNotIn("ghp_", event["detail"])
        self.assertNotIn("QQQQ", event["detail"])

    def test_unparseable_state_gives_null_session(self):
        (self.repo / ".verk/state.json").write_text("{broken")
        verk.append_event(self.repo, "phase", "phase: x", phase="x")
        self.assertIsNone(read_events(self.repo)[0]["session"])


# ---------------------------------------------------------------- hooks

class HookTest(LiveRepoTest):
    def setUp(self):
        super().setUp()
        self.commit("README.md")
        self.init_state()
        self.run_verk("state", "set-session", "s1")
        self.run_verk("state", "set", "phase=review")

    def hook(self, event, command="hook", cwd=None, raw=None):
        stdin = raw if raw is not None else json.dumps(event)
        proc = subprocess.run([sys.executable, str(SCRIPT), command],
                              cwd=cwd or self.tmp.name, input=stdin, capture_output=True,
                              text=True, env=self.env())
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return proc.stdout

    def pre(self, tool="Agent", session="s1", cwd=None, **extra):
        event = {"hook_event_name": "PreToolUse", "tool_name": tool, "session_id": session,
                 "cwd": str(cwd or self.repo),
                 "tool_input": {"subagent_type": "egm:egm-synthesizer",
                                "description": "Run the review",
                                "prompt": "Review the design. " * 100}}
        event.update(extra)
        return event

    def test_agent_started(self):
        self.assertEqual(self.hook(self.pre()), "")
        ev = self.events("agent_started")
        self.assertEqual(len(ev), 1)
        e = ev[0]
        self.assertEqual((e["source"], e["agent_type"], e["description"]),
                         ("hook", "egm:egm-synthesizer", "Run the review"))
        self.assertEqual(len(e["prompt"]), 600)
        self.assertIsNone(e["parent_type"])
        self.assertEqual(e["summary"], "egm:egm-synthesizer started: Run the review")

    def test_parent_type_from_subagent(self):
        self.hook(self.pre(agent_type="egm:egm-synthesizer",
                           tool_input={"subagent_type": "egm:egm-design", "prompt": "p"}))
        e = self.events("agent_started")[0]
        self.assertEqual((e["agent_type"], e["parent_type"], e["description"]),
                         ("egm:egm-design", "egm:egm-synthesizer", None))

    def test_task_tool_also_logged_and_taskcreate_ignored(self):
        self.hook(self.pre(tool="Task"))
        self.hook(self.pre(tool="TaskCreate"))
        self.assertEqual(len(self.events("agent_started")), 1)

    def test_other_session_and_non_verk_cwd_write_nothing(self):
        self.hook(self.pre(session="s2"))
        other = Path(self.tmp.name) / "other"
        other.mkdir()
        self.assertEqual(self.hook(self.pre(cwd=other)), "")
        self.assertEqual(self.events("agent_started"), [])
        self.assertFalse((other / ".verk").exists())

    def test_subdirectory_cwd(self):
        (self.repo / "src").mkdir()
        self.hook(self.pre(cwd=self.repo / "src"))
        self.assertEqual(len(self.events("agent_started")), 1)

    def test_bad_json_prints_nothing(self):
        self.assertEqual(self.hook(None, raw="not json"), "")
        self.assertEqual(self.hook(None, raw="[1, 2]"), "")
        self.assertEqual(self.hook({"hook_event_name": "PreToolUse", "tool_name": "Agent",
                                    "session_id": "s1", "cwd": str(self.repo),
                                    "tool_input": "weird"}), "")

    def test_subagent_stop(self):
        self.hook({"hook_event_name": "SubagentStop", "session_id": "s1", "cwd": str(self.repo),
                   "agent_type": "Explore", "agent_id": "a-1",
                   "last_assistant_message": "Found it. " * 200})
        self.hook({"hook_event_name": "SubagentStop", "session_id": "s1", "cwd": str(self.repo),
                   "agent_type": "Explore", "agent_id": "a-2"})
        first, second = self.events("agent_finished")
        self.assertEqual((first["agent_type"], first["agent_id"]), ("Explore", "a-1"))
        self.assertEqual(len(first["answer"]), 800)
        self.assertEqual(first["summary"], "Explore finished")
        self.assertIsNone(second["answer"])

    def test_subagent_stop_without_type_writes_nothing(self):
        for extra in ({"agent_type": ""}, {}):
            self.hook(dict({"hook_event_name": "SubagentStop", "session_id": "s1",
                            "cwd": str(self.repo), "agent_id": "helper-1",
                            "last_assistant_message": "private text"}, **extra))
        self.assertEqual(self.events("agent_finished"), [])

    def test_stop_hook_blocks_and_writes_turn_end(self):
        out = self.hook({"hook_event_name": "Stop", "session_id": "s1", "cwd": str(self.repo),
                         "stop_hook_active": False}, command="stop-hook")
        self.assertEqual(json.loads(out)["decision"], "block")
        ev = self.events("turn_end")
        self.assertEqual(len(ev), 1)
        self.assertTrue(ev[0]["blocked"])
        self.run_verk("state", "set-stall", "repeat", "x")
        self.assertEqual(self.hook({"hook_event_name": "Stop", "session_id": "s1",
                                    "cwd": str(self.repo)}, command="stop-hook"), "")
        self.assertFalse(self.events("turn_end")[-1]["blocked"])

    def test_hooks_json_entries(self):
        hooks = json.loads((ROOT / "hooks/hooks.json").read_text())["hooks"]
        self.assertIn("stop-hook", hooks["Stop"][0]["hooks"][0]["command"])
        pre = hooks["PreToolUse"][0]
        self.assertEqual(pre["matcher"], "Agent|Task")
        for entry in (pre, hooks["SubagentStop"][0]):
            cmd = entry["hooks"][0]
            self.assertTrue(cmd["command"].endswith("scripts/verk.py hook"))
            self.assertEqual(cmd["timeout"], 5)
        self.assertNotIn("matcher", hooks["SubagentStop"][0])


# ---------------------------------------------------------------- snapshot fixtures

def iso_ago(seconds: float) -> str:
    return verk_live.iso(time.time() - seconds)


class Fixture:
    """A run's files on disk, without git: enough for snapshot()."""

    def __init__(self, root: Path, name="app", **state):
        self.repo = root / name
        (self.repo / ".verk").mkdir(parents=True)
        self.run_id = state.pop("run_id", "abcdef012345")
        self.data = {
            "version": 3, "phase": "implement", "slug": "demo", "kind": "existing",
            "design_doc": "docs/designs/demo.md", "decisions_file": "docs/designs/demo.decisions.md",
            "freeze_commit": None, "mode": "build", "round": 1, "round_cap": 10,
            "repeat_count": 0, "stall": None, "session_id": "s1", "run_id": self.run_id,
            "started_at": iso_ago(3600), "updated_at": iso_ago(0), "finished_at": None,
            "pr_url": None,
        }
        self.set(**state)

    def set(self, **state):
        self.data.update(state)
        self.write(".verk/state.json", json.dumps(self.data))
        return self

    def write(self, rel_path, text):
        path = self.repo / rel_path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def event(self, kind, ago=0, **fields):
        line = dict({"v": 1, "ts": iso_ago(ago), "session": "s1", "source": "verk",
                     "kind": kind, "summary": f"{kind} summary"}, **fields)
        with open(self.repo / ".verk/events.jsonl", "a", encoding="utf-8") as fh:
            fh.write(json.dumps(line) + "\n")

    def round(self, n, checks, test_count=None, **extra):
        full = []
        for c in checks:
            full.append(dict({"exit_code": 0 if c.get("passed") else 1, "stdout_tail": "OUT-TAIL",
                              "stderr_tail": "ERR-TAIL", "first_error_line": "",
                              "kind": "plain", "counted": True}, **c))
        self.write(f".verk/rounds/{n}/verify.json",
                   json.dumps(dict({"round": n, "test_count": test_count, "checks": full}, **extra)))

    def age(self, seconds):
        """Make every file and the state look idle for this long."""
        self.set(updated_at=iso_ago(seconds))
        stamp = time.time() - seconds
        for path in self.repo.rglob("*"):
            if path.is_file():
                os.utime(path, (stamp, stamp))

    def register(self, home: Path, registered_ago=0):
        runs = home / "runs"
        runs.mkdir(parents=True, exist_ok=True)
        entry = {"v": 1, "repo": str(self.repo), "slug": self.data["slug"], "run_id": self.run_id,
                 "started_at": self.data["started_at"], "registered_at": iso_ago(registered_ago)}
        (runs / f"{self.run_id}.json").write_text(json.dumps(entry))

    def snap(self):
        return verk_live.snapshot(self.repo, time.time())


class TempTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(os.path.realpath(self.tmp.name))

    def tearDown(self):
        self.tmp.cleanup()

    def fixture(self, name="app", **state):
        return Fixture(self.root, name, **state)


LOOKS = {c[2]: i for i, c in enumerate(verk_live.COLUMNS)}


class SnapshotStatusTest(TempTest):
    def status(self, f):
        return f.snap()["status"]

    def test_basic_statuses(self):
        self.assertEqual(self.status(self.fixture("a", phase="implement")), "running")
        self.assertEqual(self.status(self.fixture("b", phase="brainstorm")), "with_you")
        self.assertEqual(self.status(self.fixture("c", phase="preflight")), "with_you")
        self.assertEqual(self.status(self.fixture("d", stall={"reason": "repeat", "detail": "x"})),
                         "stalled")
        self.assertEqual(self.status(self.fixture("e", phase="done")), "done")
        self.assertEqual(self.status(self.fixture("f", phase="stopped")), "stopped")
        gone = self.fixture("g")
        (gone.repo / ".verk/state.json").unlink()
        snap = verk_live.snapshot(gone.repo, time.time(), {"run_id": "abcdef012345", "slug": "demo"})
        self.assertEqual((snap["status"], snap["id"], snap["slug"]), ("missing", "abcdef012345", "demo"))
        self.assertEqual({c["look"] for c in snap["columns"]}, {"not_reached"})

    def test_silent_unattended(self):
        f = self.fixture(phase="implement")
        f.age(25 * 60)
        snap = f.snap()
        self.assertEqual(snap["status"], "silent")
        self.assertIsNotNone(snap["last_activity"])
        f.age(15 * 60)
        self.assertEqual(f.snap()["status"], "running")

    def test_open_agent_raises_threshold(self):
        f = self.fixture(phase="review")
        f.event("agent_started", ago=25 * 60, agent_type="egm:egm-synthesizer")
        f.age(25 * 60)
        self.assertEqual(f.snap()["status"], "running")
        f.age(65 * 60)
        (f.repo / ".verk/events.jsonl").unlink()
        f.event("agent_started", ago=65 * 60, agent_type="egm:egm-synthesizer")
        self.assertEqual(f.snap()["status"], "silent")

    def test_closed_agent_does_not_raise_threshold(self):
        f = self.fixture(phase="review")
        f.event("agent_started", ago=30 * 60, agent_type="Explore")
        f.event("agent_finished", ago=25 * 60, agent_type="Explore")
        f.age(25 * 60)
        self.assertEqual(f.snap()["status"], "silent")

    def test_open_verify_raises_threshold(self):
        f = self.fixture(phase="implement")
        f.event("verify_started", ago=25 * 60, round=3)
        f.age(25 * 60)
        self.assertEqual(f.snap()["status"], "running")
        f.event("verify_finished", ago=25 * 60, round=3, passed=False)
        f.age(25 * 60)
        self.assertEqual(f.snap()["status"], "silent")

    def test_attended_idle(self):
        f = self.fixture(phase="brainstorm")
        f.age(60 * 60)
        self.assertEqual(f.snap()["status"], "with_you")
        f.age(3 * 60 * 60)
        self.assertEqual(f.snap()["status"], "silent")

    def test_stalled_wins_over_silent(self):
        f = self.fixture(phase="implement", stall={"reason": "cap", "detail": ""})
        f.age(5 * 60 * 60)
        self.assertEqual(f.snap()["status"], "stalled")

    def test_target_stall_is_no_alarm(self):
        f = self.fixture(phase="pr", stall={"reason": "target", "detail": "metric-miss:lat"})
        snap = f.snap()
        self.assertEqual(snap["status"], "running")
        self.assertTrue(snap["evaluation"])
        self.assertIsNone(snap["stall"])
        self.assertEqual(snap["columns"][6]["badge"], "evaluation")
        self.assertNotIn("failed", [c["look"] for c in snap["columns"]])
        f.set(phase="done")
        snap = f.snap()
        self.assertEqual((snap["status"], snap["evaluation"]), ("done", True))
        self.assertEqual(snap["columns"][6]["badge"], "evaluation")


class SnapshotColumnsTest(TempTest):
    def looks(self, snap):
        return [c["look"] for c in snap["columns"]]

    def test_looks_per_phase(self):
        for phase, idx in LOOKS.items():
            snap = self.fixture(phase, phase=phase).snap()
            expected = ["done"] * idx + ["in_progress"] + ["not_reached"] * (6 - idx)
            self.assertEqual(self.looks(snap), expected, phase)
        snap = self.fixture("done", phase="done").snap()
        self.assertEqual(self.looks(snap), ["done"] * 7)
        cols = snap["columns"]
        self.assertEqual([c["id"] for c in cols], ["00", "01", "02", "03", "04", "05", "06"])
        self.assertEqual([c["title"] for c in cols],
                         ["Preflight", "Brainstorm", "Draft", "Review", "Freeze + baseline",
                          "Implement", "PR"])
        self.assertEqual([c["unattended"] for c in cols], [False, False] + [True] * 5)

    def test_stalled_column_failed(self):
        snap = self.fixture(phase="review", stall={"reason": "egm:review", "detail": "x"}).snap()
        self.assertEqual(snap["columns"][3]["look"], "failed")
        self.assertEqual(snap["current_column"] if "current_column" in snap else
                         verk_live.summary(snap)["current_column"], "03")

    def test_empty_repo_na(self):
        snap = self.fixture(phase="implement", kind="empty").snap()
        self.assertEqual(snap["columns"][0]["look"], "na")
        self.assertTrue(all(i["na"] for i in snap["columns"][0]["items"]))
        baseline = [i for i in snap["columns"][4]["items"] if i["label"] == "baseline"][0]
        self.assertTrue(baseline["na"])
        existing = self.fixture("x", phase="implement").snap()
        self.assertEqual(existing["columns"][0]["look"], "done")

    def test_stopped_column(self):
        f = self.fixture(phase="stopped")
        cols = f.snap()["columns"]
        self.assertTrue(cols[0]["stopped"])
        f.write(".verk/egm/concepts_brief.md", "# Brief title\n")
        self.assertTrue(f.snap()["columns"][1]["stopped"])
        f.write("docs/designs/demo.md", "# The design\n")
        self.assertTrue(f.snap()["columns"][2]["stopped"])
        f.write(".verk/egm/consolidated_review_report.md", "x")
        self.assertTrue(f.snap()["columns"][3]["stopped"])
        f.set(freeze_commit="a" * 40)
        self.assertTrue(f.snap()["columns"][4]["stopped"])
        f.round(1, [{"id": "tests", "passed": True}])
        snap = f.snap()
        self.assertEqual([c["stopped"] for c in snap["columns"]], [False] * 5 + [True, False])
        self.assertEqual(self.looks(snap)[:5], ["done"] * 5)
        self.assertEqual(verk_live.summary(snap)["current_column"], "05")
        self.assertNotIn("failed", self.looks(snap))

    def test_column_facts(self):
        f = self.fixture(phase="pr", freeze_commit="0123456789" * 4, round=3, repeat_count=1,
                         pr_url="https://github.com/o/r/pull/1")
        f.write(".verk/codebase.md", "# summary\n")
        f.round(0, [{"id": "tests", "passed": True, "kind": "baseline"}], 80)
        f.round(1, [{"id": "tests", "passed": False}, {"id": "look", "passed": True, "kind": "manual",
                                                       "counted": False}])
        f.round(2, [{"id": "tests", "passed": True}])
        f.write(".verk/probe/verify.json", json.dumps({"checks": [{"id": "b", "passed": True}]}))
        f.write(".verk/egm/concepts_brief.md", "intro\n# Live view brief\n")
        f.write(".verk/egm/stage1_report.md", "x")
        f.write("docs/designs/demo.md", "# verk live view\n")
        f.write("docs/designs/demo.decisions.md", DECISIONS)
        cols = f.snap()["columns"]

        def facts(i):
            return {it["label"]: it["value"] for it in cols[i]["items"]}
        self.assertEqual(facts(0), {"codebase summary": "present", "probe": "1 passed, 0 failed"})
        self.assertEqual(facts(1)["brief"], "Live view brief")
        self.assertEqual(facts(2), {"design doc": "verk live view", "decisions": "6"})
        self.assertEqual(facts(3), {"stage1_report.md": "written", "consolidated report": "missing"})
        self.assertEqual(facts(4), {"freeze commit": "0123456", "baseline": "1 passed, 0 failed"})
        self.assertEqual(facts(5), {"round 1": "0 passed, 1 failed", "round 2": "1 passed, 0 failed",
                                    "round": "3 of 10", "repeat count": "1", "mode": "build"})
        pr = cols[6]["items"][0]
        self.assertEqual((pr["value"], pr["href"]), ("https://github.com/o/r/pull/1",
                                                     "https://github.com/o/r/pull/1"))

    def test_non_http_pr_url_is_not_a_link(self):
        snap = self.fixture(pr_url="javascript:alert(1)").snap()
        self.assertIsNone(snap["pr_url"])
        self.assertIsNone(snap["columns"][6]["items"][0]["href"])


DECISIONS = """# Decisions made by verk

Intro text.

## D1: Which port?
*   **Phase / gate:** draft
*   **Options:** 7319; 8080
*   **Chosen:** 7319
*   **Source:** brief
*   **Why:** The brief says so.

## D2: Which poll interval?
*   **Phase / gate:** draft
*   **Options:** 1 s; 2 s
*   **Chosen:** 2 s
*   **Source:** research
*   **Why:** Enough for a person.
*   **Evidence:** [MDN fetch](https://developer.mozilla.org/fetch), fetched 2026-12-13; [Spec](https://fetch.spec.whatwg.org/)

## D3: An unlisted gate
*   **Phase / gate:** review
*   **Options:** a; b
*   **Chosen:** a
*   **Source:** judgment (unlisted gate)
*   **Why:** It was not in the table.

## D4: A judgment call
*   **Phase / gate:** implement
*   **Options:** a; b
*   **Chosen:** b
*   **Source:** judgment
*   **Why:** Simpler,
    and shorter.

## D5: A repo rule
*   **Phase / gate:** implement
*   **Options:** a; b
*   **Chosen:** a
*   **Source:** repo
*   **Why:** The repo does it.

## Not a decision heading
free text without bullets
"""


class SnapshotCardsTest(TempTest):
    def test_stall_card_repeat(self):
        f = self.fixture(phase="implement", round=5,
                         stall={"reason": "repeat", "detail": "tests|1|boom"})
        f.round(4, [{"id": "tests", "passed": False, "first_error_line": "boom token=s3cr3t"},
                    {"id": "build", "passed": True},
                    {"id": "tests-new", "passed": False, "counted": False,
                     "first_error_line": "not counted"},
                    {"id": "lat", "passed": False, "kind": "metric", "first_error_line": "slow"}])
        card = f.snap()["stall"]
        self.assertEqual(card["rounds_run"], 4)
        self.assertEqual(card["failing"], [{"id": "tests", "first_error_line": "boom token=[redacted]"},
                                           {"id": "lat", "first_error_line": "slow"}])
        self.assertEqual(card["question"],
                         "Stalled after 4 rounds. Failing: tests: boom token=[redacted]; lat: slow")
        self.assertEqual(card["choices"], ["Hint and continue", "More rounds", "Stop"])
        self.assertEqual(card["reason"], "repeat")

    def test_stall_card_other_reasons(self):
        card = self.fixture("a", phase="review",
                            stall={"reason": "egm:review", "detail": "zoom-out failed"}).snap()["stall"]
        self.assertEqual(card["question"], "Stalled (egm:review): zoom-out failed")
        self.assertEqual(card["choices"], ["Retry phase", "Stop"])
        self.assertEqual(card["failing"], [])
        card = self.fixture("b", stall={"reason": "refused", "detail": "rm"}).snap()["stall"]
        self.assertEqual(card["choices"], ["Hint and continue", "Stop"])
        card = self.fixture("c", stall={"reason": "weird", "detail": ""}).snap()["stall"]
        self.assertEqual(card["choices"], ["Stop"])
        self.assertEqual(verk_live.stall_choices("script:baseline"), ["Retry phase", "Stop"])
        self.assertEqual(verk_live.stall_choices("target"), [])

    def test_decisions_order_and_evidence(self):
        entries = verk_live.parse_decisions(DECISIONS)
        self.assertEqual([e.get("n") for e in entries], [3, 4, 2, 5, 1, None])
        research = entries[2]
        self.assertEqual(research["evidence"],
                         [{"title": "MDN fetch", "url": "https://developer.mozilla.org/fetch"},
                          {"title": "Spec", "url": "https://fetch.spec.whatwg.org/"}])
        self.assertEqual(entries[1]["why"], "Simpler, and shorter.")
        self.assertEqual(entries[0]["question"], "An unlisted gate")
        self.assertIn("raw", entries[-1])
        self.assertNotIn("raw", entries[0])

    def test_decisions_in_snapshot(self):
        f = self.fixture()
        f.write("docs/designs/demo.decisions.md", DECISIONS)
        self.assertEqual(len(f.snap()["decisions"]), 6)

    def test_evidence(self):
        f = self.fixture(round=3)
        f.round(0, [{"id": "tests", "passed": False, "kind": "baseline"},
                    {"id": "lat", "passed": True, "kind": "metric", "median": 10.0,
                     "target_value": None},
                    {"id": "look", "passed": True, "kind": "manual", "counted": False}], 83)
        f.round(1, [{"id": "tests", "passed": True, "kind": "baseline", "known_failing": True},
                    {"id": "lat", "passed": False, "kind": "metric", "median": 9.0, "target_value": 8.0},
                    {"id": "compile", "passed": False}], 90)
        f.round(2, [{"id": "tests", "passed": True, "kind": "baseline", "known_failing": True},
                    {"id": "lat", "passed": True, "kind": "metric", "median": 7.5, "target_value": 8.0},
                    {"id": "compile", "passed": True}], 95)
        ev = f.snap()["evidence"]
        self.assertEqual(ev["checks"], [
            {"id": "tests", "kind": "baseline", "base": "fail", "latest": "known_failing"},
            {"id": "lat", "kind": "metric", "base": "pass", "latest": "pass"},
            {"id": "compile", "kind": "plain", "base": None, "latest": "pass"},
        ])
        self.assertEqual(ev["test_count"], {"base": 83, "latest": 95})
        self.assertEqual(ev["metrics"], [{"id": "lat", "target": 8.0, "by_round": [
            {"round": 0, "median": 10.0}, {"round": 1, "median": 9.0}, {"round": 2, "median": 7.5}]}])

    def test_no_output_tails_anywhere(self):
        f = self.fixture(round=2, stall={"reason": "repeat", "detail": "x"})
        f.round(0, [{"id": "tests", "passed": True}])
        f.round(1, [{"id": "tests", "passed": False}])
        f.write(".verk/probe/verify.json", json.dumps({"checks": [
            {"id": "b", "passed": True, "stdout_tail": "OUT-TAIL", "stderr_tail": "ERR-TAIL"}]}))
        text = json.dumps(f.snap())
        for word in ("stdout_tail", "stderr_tail", "OUT-TAIL", "ERR-TAIL"):
            self.assertNotIn(word, text)

    def test_broken_files_give_errors(self):
        f = self.fixture(round=2)
        f.write(".verk/rounds/1/verify.json", "{broken")
        snap = f.snap()
        self.assertEqual([e["file"] for e in snap["errors"]], [".verk/rounds/1/verify.json"])
        self.assertEqual(snap["evidence"]["checks"], [])
        f.write(".verk/state.json", "{broken")
        snap = f.snap()
        self.assertIn(".verk/state.json", [e["file"] for e in snap["errors"]])
        self.assertNotEqual(snap["status"], "missing")

    def test_ticker(self):
        f = self.fixture(phase="review")
        f.event("phase", ago=100, phase="review")
        f.event("agent_started", ago=90, agent_type="egm:egm-design", description="d1", prompt="p1")
        f.event("agent_started", ago=80, agent_type="egm:egm-design", description="d2", prompt="p2")
        f.event("agent_finished", ago=70, agent_type="egm:egm-design", answer="a1")
        f.event("agent_started", ago=60, agent_type="Explore", description="d3")
        f.event("agent_finished", ago=50, agent_type="Explore", answer=None)
        f.event("turn_end", ago=40, blocked=True)
        snap = f.snap()
        kinds = [e["kind"] for e in snap["events"]]
        self.assertNotIn("turn_end", kinds)
        self.assertEqual(kinds[0], "agent_finished")
        self.assertEqual(kinds[-1], "phase")
        starts = {e["description"]: e for e in snap["events"] if e["kind"] == "agent_started"}
        self.assertEqual((starts["d1"]["answer"], starts["d1"]["answer_uncertain"], starts["d1"]["open"]),
                         ("a1", True, False))
        self.assertTrue(starts["d2"]["open"])
        self.assertEqual((starts["d3"]["open"], starts["d3"]["answer"]), (False, None))
        self.assertEqual(snap["open_agents"], 1)
        # turn_end still counts as activity.
        self.assertEqual(snap["last_activity"] >= iso_ago(41), True)

    def test_ticker_keeps_newest_100(self):
        f = self.fixture()
        for i in range(130):
            f.event("check_started", ago=200 - i, check=f"c{i}")
        events = f.snap()["events"]
        self.assertEqual(len(events), 100)
        self.assertEqual(events[0]["check"], "c129")


class StallTableTest(unittest.TestCase):
    """SKILL.md step 10's table and STALL_CHOICES must agree."""

    def test_table_matches(self):
        text = (ROOT / "skills/verk/SKILL.md").read_text()
        section = text[text.index("## 10. Stall"):text.index("## 11.")]
        table = {}
        for line in section.splitlines():
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if len(cells) != 2 or not cells[0].startswith("`"):
                continue
            choices = tuple(re.findall(r'"([^"]+)"', cells[1]))
            for reason in re.findall(r"`([^`]+)`", cells[0]):
                table[re.sub(r"<[^>]*>", "*", reason)] = choices
        expected = {k: v for k, v in verk_live.STALL_CHOICES.items() if k != "target"}
        self.assertEqual(table, expected)


# ---------------------------------------------------------------- server

class ServerTest(TempTest):
    """make_server in a thread on port 0. PATH has no docker."""

    def setUp(self):
        super().setUp()
        self.home = self.root / "home"
        self.home.mkdir()
        self.old_path = os.environ.get("PATH", "")
        self.old_container = os.environ.pop("VERK_CONTAINER", None)
        empty_bin = self.root / "empty-bin"
        empty_bin.mkdir()
        os.environ["PATH"] = str(empty_bin)
        verk_live.reset_discovery()
        self.servers = []

    def tearDown(self):
        for server, thread in self.servers:
            server.shutdown()
            server.server_close()
            thread.join(5)
        os.environ["PATH"] = self.old_path
        if self.old_container is not None:
            os.environ["VERK_CONTAINER"] = self.old_container
        verk_live.reset_discovery()
        super().tearDown()

    def start(self, home=None):
        server = verk_live.make_server("127.0.0.1", 0, home or self.home)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.servers.append((server, thread))
        return server.server_address[1]

    def request(self, port, path, method="GET", headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        try:
            conn.request(method, path, headers=headers or {})
            resp = conn.getresponse()
            return resp.status, {k.lower(): v for k, v in resp.getheaders()}, resp.read()
        finally:
            conn.close()

    def get_json(self, port, path):
        code, headers, body = self.request(port, path)
        self.assertEqual(code, 200, body)
        return json.loads(body)


class ServerRoutesTest(ServerTest):
    def setUp(self):
        super().setUp()
        self.run = self.fixture(phase="review")
        self.run.register(self.home)
        self.port = self.start()

    def test_health(self):
        health = self.get_json(self.port, "/api/health")
        version = json.loads((ROOT / ".claude-plugin/plugin.json").read_text())["version"]
        self.assertEqual(health, {"app": "verk-live", "version": version, "api": 1,
                                  "pid": os.getpid()})

    def test_page(self):
        code, headers, body = self.request(self.port, "/")
        self.assertEqual(code, 200)
        self.assertIn(b"verk live", body)
        self.assertTrue(headers["content-type"].startswith("text/html"))
        self.assertEqual(headers["cache-control"], "no-store")
        self.assertIn("default-src 'self'", headers["content-security-policy"])
        self.assertFalse(any(k.startswith("access-control") for k in headers))
        page = body.decode("utf-8")
        self.assertIn("<title>verk live</title>", page)
        for tag in re.findall(r"<script\b[^>]*>", page):
            self.assertIn("src=", tag)
        self.assertNotIn("http://", page)
        self.assertNotIn("https://", page)
        self.assertEqual(headers["content-security-policy"], CSP)

    def test_runs_and_run(self):
        data = self.get_json(self.port, "/api/runs")
        self.assertEqual(data["api"], 1)
        self.assertEqual(data["containers"], [])
        (run,) = data["runs"]
        self.assertEqual((run["id"], run["where"], run["status"], run["current_column"]),
                         ("abcdef012345", "local", "running", "03"))
        self.assertEqual(run["repo_name"], "app")
        for key in ("columns", "decisions", "evidence", "events"):
            self.assertNotIn(key, run)
        snap = self.get_json(self.port, "/api/runs/abcdef012345")
        self.assertEqual(len(snap["columns"]), 7)
        self.assertEqual(snap["where"], "local")

    def test_unknown_ids_404(self):
        for path in ("/api/runs/0123456789ab", "/api/runs/../../etc/passwd",
                     "/api/runs/..%2F..%2Fetc", "/api/runs/c-verk-x~abcdef012345", "/nope"):
            code, _, _ = self.request(self.port, path)
            self.assertEqual(code, 404, path)

    def test_bad_host_403(self):
        for host in ("evil.example", "evil.example:7319", "127.0.0.1.evil.example", "localhost:x"):
            code, headers, _ = self.request(self.port, "/api/health", headers={"Host": host})
            self.assertEqual(code, 403, host)
        for host in ("localhost", "localhost:7319", "[::1]:7319", "127.0.0.1"):
            code, _, _ = self.request(self.port, "/api/health", headers={"Host": host})
            self.assertEqual(code, 200, host)

    def test_other_methods_405(self):
        for method in ("POST", "PUT", "DELETE", "HEAD"):
            code, headers, _ = self.request(self.port, "/api/runs", method=method)
            self.assertEqual(code, 405, method)
            self.assertEqual(headers.get("allow"), "GET")

    def test_etag_304(self):
        code, headers, body = self.request(self.port, "/api/runs")
        etag = headers["etag"]
        code, headers, body = self.request(self.port, "/api/runs", headers={"If-None-Match": etag})
        self.assertEqual((code, body), (304, b""))
        self.run.set(phase="implement")
        code, _, _ = self.request(self.port, "/api/runs", headers={"If-None-Match": etag})
        self.assertEqual(code, 200)

    def test_index_visibility(self):
        # A repo that started a new run hides the old entry.
        other = self.fixture("other", run_id="111111111111")
        other.register(self.home)
        other.set(run_id="222222222222")
        # A gone repo is shown as missing for 72 h, then hidden.
        gone = self.fixture("gone", run_id="333333333333")
        gone.register(self.home)
        (gone.repo / ".verk/state.json").unlink()
        old = self.fixture("old", run_id="444444444444")
        old.register(self.home, registered_ago=73 * 3600)
        (old.repo / ".verk/state.json").unlink()
        runs = {r["id"]: r["status"] for r in self.get_json(self.port, "/api/runs")["runs"]}
        self.assertEqual(runs, {"abcdef012345": "running", "333333333333": "missing"})
        code, _, _ = self.request(self.port, "/api/runs/111111111111")
        self.assertEqual(code, 404)


class FederationTest(ServerTest):
    """A container's server (a subprocess) appears on the host's dashboard."""

    def setUp(self):
        super().setUp()
        self.procs = []
        # The "container": its own VERK_HOME with one run, and no docker.
        inner_home = self.root / "inner-home"
        inner = self.fixture("inner", run_id="cccccccccccc", phase="implement")
        inner.register(inner_home)
        env = dict(os.environ, VERK_HOME=str(inner_home), PATH=os.environ["PATH"])
        env.pop("VERK_CONTAINER", None)
        proc = subprocess.Popen([sys.executable, str(SCRIPT), "live", "--foreground", "--port", "0"],
                                env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.procs.append(proc)
        self.inner_port = json.loads(proc.stdout.readline())["port"]
        # A hostile "container" that answers with more than 2 MB.
        big = http.server.HTTPServer(("127.0.0.1", 0), BigHandler)
        thread = threading.Thread(target=big.serve_forever, daemon=True)
        thread.start()
        self.servers.append((big, thread))
        # A fake docker naming three containers; one has no published port.
        fake_bin = self.root / "fake-bin"
        fake_bin.mkdir()
        docker = fake_bin / "docker"
        docker.write_text(
            "#!/bin/sh\n"
            "case \"$1\" in\n"
            "  ps) printf 'verk-o-r\\nverk-big\\nverk-old\\n' ;;\n"
            "  port) case \"$2\" in\n"
            f"    verk-o-r) echo '127.0.0.1:{self.inner_port}' ;;\n"
            f"    verk-big) echo '127.0.0.1:{big.server_address[1]}' ;;\n"
            "    *) echo 'Error: No public port' >&2; exit 1 ;;\n"
            "  esac ;;\n"
            "esac\n")
        docker.chmod(0o755)
        os.environ["PATH"] = str(fake_bin)
        verk_live.reset_discovery()
        self.port = self.start()

    def tearDown(self):
        for proc in self.procs:
            proc.terminate()
            proc.wait(5)
            proc.stdout.close()
            proc.stderr.close()
        super().tearDown()

    def test_container_runs_merged_and_proxied(self):
        data = self.get_json(self.port, "/api/runs")
        self.assertEqual([(r["id"], r["where"]) for r in data["runs"]],
                         [("c-verk-o-r~cccccccccccc", "verk-o-r")])
        self.assertEqual(sorted((c["name"], c["state"]) for c in data["containers"]),
                         [("verk-big", "unreachable"), ("verk-o-r", "ok"), ("verk-old", "no_port")])
        snap = self.get_json(self.port, "/api/runs/c-verk-o-r~cccccccccccc")
        self.assertEqual((snap["id"], snap["where"], len(snap["columns"])),
                         ("c-verk-o-r~cccccccccccc", "verk-o-r", 7))
        self.assertEqual(snap["columns"][5]["look"], "in_progress")
        for path in ("/api/runs/c-verk-nope~cccccccccccc", "/api/runs/c-verk-o-r~dddddddddddd",
                     "/api/runs/c-verk-big~cccccccccccc", "/api/runs/c-verk-old~cccccccccccc"):
            code, _, _ = self.request(self.port, path)
            self.assertEqual(code, 404, path)

    def test_discovery_skipped_inside_container(self):
        os.environ["VERK_CONTAINER"] = "1"
        try:
            verk_live.reset_discovery()
            self.assertEqual(verk_live.discover_containers(), [])
        finally:
            del os.environ["VERK_CONTAINER"]


class BigHandler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802
        body = b'{"runs": [], "pad": "' + b"x" * (2 * 1024 * 1024 + 10) + b'"}'
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def log_message(self, *args):
        return


CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
       "img-src 'self' data:; font-src 'self'; connect-src 'self'; base-uri 'none'; "
       "form-action 'none'; frame-ancestors 'none'")
LIVE = ROOT / "scripts" / "live"
WEB = ROOT / "web"


class AssetRouteTest(ServerTest):
    """The built page's files under /assets/, and nothing else."""

    def setUp(self):
        super().setUp()
        self.port = self.start()

    def raw_get(self, path, host=None):
        # http.client sends the path as given, so '..' is not normalised away.
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            conn.putrequest("GET", path, skip_host=True)
            conn.putheader("Host", host or f"127.0.0.1:{self.port}")
            conn.endheaders()
            resp = conn.getresponse()
            return resp.status, {k.lower(): v for k, v in resp.getheaders()}, resp.read()
        finally:
            conn.close()

    def expected_type(self, name):
        return verk_live.ASSET_TYPES[name.rsplit(".", 1)[1]]

    def test_page_assets_served(self):
        _, _, body = self.request(self.port, "/")
        refs = re.findall(r'"(/assets/[^"]+)"', body.decode("utf-8"))
        self.assertTrue(any(r.endswith(".js") for r in refs), refs)
        self.assertTrue(any(r.endswith(".css") for r in refs), refs)
        stamp = json.loads((LIVE / "build.json").read_text())
        for path in refs + ["/" + f for f in stamp["files"]]:
            code, headers, data = self.raw_get(path)
            self.assertEqual(code, 200, path)
            self.assertEqual(headers["content-type"], self.expected_type(path), path)
            self.assertEqual(data, (LIVE / path.lstrip("/")).read_bytes())
            self.assertEqual(headers["cache-control"], "no-store")
            self.assertEqual(headers["content-security-policy"], CSP)
            self.assertEqual(headers["x-content-type-options"], "nosniff")

    def test_bad_paths_404(self):
        for path in ("/assets/../verk.py", "/assets/..%2Fverk.py", "/assets/%2e%2e/verk.py",
                     "/assets/sub/x.js", "/assets/x.exe", "/assets/missing.js",
                     "/assets/", "/assets/..js", "/assets/%2e%2e%2fverk_live.js",
                     "/live/index.html", "/verk.py"):
            code, headers, _ = self.raw_get(path)
            self.assertEqual(code, 404, path)
            self.assertTrue(headers["content-type"].startswith("application/json"), path)

    def test_asset_path_checks(self):
        self.assertIsNone(verk_live.asset_path("/assets/a%2Fb.js"))
        self.assertIsNone(verk_live.asset_path("/static/x.js"))
        stamp = json.loads((LIVE / "build.json").read_text())
        name = stamp["files"][0]
        self.assertEqual(verk_live.asset_path("/" + name), (LIVE / name).resolve())

    def test_bad_host_403(self):
        stamp = json.loads((LIVE / "build.json").read_text())
        code, _, _ = self.raw_get("/" + stamp["files"][0], host="evil.example")
        self.assertEqual(code, 403)

    def test_head_405(self):
        stamp = json.loads((LIVE / "build.json").read_text())
        code, _, _ = self.request(self.port, "/" + stamp["files"][0], method="HEAD")
        self.assertEqual(code, 405)


class BuildStampTest(unittest.TestCase):
    """scripts/live/build.json matches the web/ source it was built from."""

    def test_stamp_matches_source(self):
        stamp = json.loads((LIVE / "build.json").read_text())
        self.assertEqual(verk_live.source_hash(WEB), stamp["source_sha256"],
                         "run `npm ci && npm run build` in web/")
        on_disk = sorted("assets/" + p.relative_to(LIVE / "assets").as_posix()
                         for p in (LIVE / "assets").rglob("*") if p.is_file())
        self.assertEqual(stamp["files"], on_disk)
        self.assertEqual(sorted(p.name for p in LIVE.iterdir() if not p.name.startswith(".")
                                and p.name != "__pycache__"),
                         ["assets", "build.json", "index.html"])

    def test_hash_ignores_crlf_and_dot_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            copy = Path(tmp) / "web"
            for name, path in verk_live.source_files(WEB):
                target = copy / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(path.read_bytes())
            first = verk_live.source_hash(copy)
            self.assertEqual(first, verk_live.source_hash(WEB))
            main = copy / "src" / "main.tsx"
            main.write_bytes(main.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
            self.assertEqual(verk_live.source_hash(copy), first)
            (copy / "src" / ".DS_Store").write_bytes(b"junk")
            (copy / ".DS_Store").write_bytes(b"junk")
            (copy / "node_modules" / "x").mkdir(parents=True)
            (copy / "node_modules" / "x" / "index.js").write_text("x")
            (copy / "src" / "node_modules").mkdir()
            (copy / "src" / "node_modules" / "y.ts").write_text("y")
            (copy / "notes.txt").write_text("not a source file")
            self.assertEqual(verk_live.source_hash(copy), first)
            main.write_bytes(main.read_bytes() + b"// changed\n")
            self.assertNotEqual(verk_live.source_hash(copy), first)

    def test_write_stamp(self):
        with tempfile.TemporaryDirectory() as tmp:
            web = Path(tmp) / "web"
            (web / "src").mkdir(parents=True)
            (web / "src" / "main.tsx").write_text("x\n")
            (web / "package.json").write_text("{}\n")
            assets = Path(tmp) / "live" / "assets"
            assets.mkdir(parents=True)
            (assets / "index-b.js").write_text("b")
            (assets / "index-a.css").write_text("a")
            stamp = Path(tmp) / "live" / "build.json"
            value = verk_live.write_stamp(web, assets, stamp)
            self.assertEqual(json.loads(stamp.read_text()),
                             {"source_sha256": value,
                              "files": ["assets/index-a.css", "assets/index-b.js"]})
            self.assertEqual([n for n, _ in verk_live.source_files(web)],
                             ["package.json", "src/main.tsx"])


class NoInnerHtmlTest(unittest.TestCase):
    def test_no_raw_html_in_web_src(self):
        files = [p for p in (WEB / "src").rglob("*") if p.is_file()]
        self.assertTrue(files)
        for path in files:
            text = path.read_text(encoding="utf-8", errors="replace")
            for word in ("dangerouslySetInnerHTML", "innerHTML"):
                self.assertNotIn(word, text, str(path))


BASE_TS = time.time() - 10_000


def ev(kind, at, **fields):
    """An event at BASE_TS + at seconds."""
    return dict({"v": 1, "ts": verk_live.iso(BASE_TS + at), "session": "s1",
                 "source": "hook" if kind.startswith("agent_") else "verk",
                 "kind": kind, "summary": f"{kind} summary"}, **fields)


def start(at, agent_type, parent=None, description=None, prompt="p"):
    return ev("agent_started", at, agent_type=agent_type, parent_type=parent,
              description=description or agent_type, prompt=prompt)


def finish(at, agent_type, agent_id=None, answer=None):
    return ev("agent_finished", at, agent_type=agent_type, agent_id=agent_id, answer=answer)


def build(events, egm_dir="/nonexistent-egm"):
    entries = verk_live.agent_pairs(events)
    verk_live.agent_states(entries)
    return verk_live.agent_list(entries, egm_dir)["items"]


REVIEWERS = ["egm:egm-zoom-out", "egm:egm-design", "egm:egm-style", "egm:egm-structural",
             "egm:egm-comprehension", "egm:egm-codebase-details", "egm:egm-inventive-catalyst"]
SYNTH = "egm:egm-synthesizer"


class AgentListTest(ServerTest):
    def test_phantom_finish_dropped(self):
        f = self.fixture(phase="review")
        f.event("phase", ago=100, phase="review")
        f.event("agent_started", ago=90, agent_type="Explore", parent_type=None,
                description="look", prompt="p")
        f.event("agent_finished", ago=80, agent_type="", agent_id="h1", answer="PRIVATE-1")
        f.event("agent_finished", ago=70, agent_id="h2", answer="PRIVATE-2")
        snap = f.snap()
        (item,) = snap["agents"]["items"]
        self.assertEqual((item["agent_type"], item["state"], item["result"]),
                         ("Explore", "running", None))
        self.assertEqual(snap["open_agents"], 1)
        self.assertNotIn("agent_finished", [e["kind"] for e in snap["events"]])
        self.assertNotIn("PRIVATE", json.dumps(snap))
        items = verk_live.open_items(verk_live.read_events(f.repo))
        self.assertEqual(len(items["agents"]), 1)
        self.assertEqual(items["pairs"], {})

    def test_synthesizer_waits_for_its_reviewers(self):
        events = [ev("phase", 0, phase="brainstorm"), start(10, SYNTH)]
        events += [start(20 + i, r, parent=SYNTH) for i, r in enumerate(REVIEWERS)]
        events.append(finish(30, SYNTH, "s-1", "7 reviewers started"))

        def by_type(items):
            return {i["agent_type"]: i for i in items}
        items = by_type(build(events))
        synth = items[SYNTH]
        self.assertEqual((synth["state"], synth["children"]), ("waiting", {"started": 7, "done": 0}))
        self.assertEqual(synth["phase"], "brainstorm")
        for r in REVIEWERS:
            self.assertEqual((items[r]["state"], items[r]["parent_type"]), ("running", SYNTH))
        for i, r in enumerate(REVIEWERS[:3]):
            events.append(finish(40 + i, r, f"r-{i}"))
        items = by_type(build(events))
        self.assertEqual((items[SYNTH]["state"], items[SYNTH]["children"]),
                         ("waiting", {"started": 7, "done": 3}))
        for i, r in enumerate(REVIEWERS[3:]):
            events.append(finish(50 + i, r, f"r-{i + 3}"))
        items = by_type(build(events))
        self.assertEqual((items[SYNTH]["state"], items[SYNTH]["children"]),
                         ("waiting", {"started": 7, "done": 7}))
        self.assertTrue(all(items[r]["state"] == "done" for r in REVIEWERS))
        entries = verk_live.agent_pairs(events)
        verk_live.agent_states(entries)
        self.assertEqual(len(verk_live.open_items(events, entries)["agents"]), 1)
        events.append(finish(60, SYNTH, "s-1", None))
        items = by_type(build(events))
        self.assertEqual(items[SYNTH]["state"], "done")
        self.assertEqual(items[SYNTH]["result"], "7 reviewers started")
        self.assertEqual(items[SYNTH]["finished_at"], verk_live.iso(BASE_TS + 60))
        self.assertEqual(verk_live.open_items(events)["agents"], [])

    def test_repeated_finishes_merge(self):
        events = [ev("phase", 0, phase="review"), start(10, SYNTH, description="first"),
                  start(11, SYNTH, description="second")]
        answers = ["one", None, "two", None, "three", None, "final", None]
        for i, answer in enumerate(answers):
            events.append(finish(20 + i, SYNTH, "s-1", answer))
        items = build(events)
        self.assertEqual(len(items), 2)
        first, second = items
        self.assertEqual((first["description"], first["state"], first["result"],
                          first["result_source"], first["uncertain"]),
                         ("first", "done", "final", "answer", True))
        self.assertEqual(first["finished_at"], verk_live.iso(BASE_TS + 27))
        self.assertEqual((second["state"], second["result"]), ("running", None))

    def test_finishes_without_id_never_merge(self):
        events = [ev("phase", 0, phase="draft"), start(10, "Explore", description="a"),
                  finish(11, "Explore", None, "first"), finish(12, "Explore", None, "stray"),
                  start(13, "Explore", description="b"), finish(14, "Explore", None, "second")]
        a, b = build(events)
        self.assertEqual((a["result"], a["state"]), ("first", "done"))
        self.assertEqual((b["result"], b["state"]), ("second", "done"))
        # An id-less finish after a closed entry with an id closes the next start.
        events = [start(10, "Explore", description="a"), finish(11, "Explore", "x-1", "first"),
                  start(12, "Explore", description="b"), finish(13, "Explore", None, "second")]
        a, b = build(events)
        self.assertEqual((a["result"], b["result"], b["state"]), ("first", "second", "done"))

    def test_uncertain_pairing(self):
        events = [start(10, "Explore", description="a"), start(11, "Explore", description="b"),
                  finish(12, "Explore", "e-1", "x")]
        a, b = build(events)
        self.assertEqual((a["uncertain"], a["state"]), (True, "done"))
        self.assertEqual((b["uncertain"], b["state"]), (False, "running"))

    def test_phase_assignment(self):
        events = [ev("run_started", 0), start(1, "Explore", description="pre"),
                  ev("phase", 2, phase="brainstorm"), start(3, "Explore", description="brain"),
                  ev("phase", 4, phase="review"), start(5, "Explore", description="rev"),
                  ev("phase", 6, phase="done"), start(7, "Explore", description="after"),
                  ev("phase", 8, phase="stopped"), start(9, "Explore", description="stopped")]
        self.assertEqual([(i["description"], i["phase"]) for i in build(events)],
                         [("pre", "preflight"), ("brain", "brainstorm"), ("rev", "review"),
                          ("after", "review"), ("stopped", "review")])
        self.assertIsNone(build([start(1, "Explore")])[0]["phase"])

    def reviewer_dir(self):
        egm = self.root / "egm"
        (egm / "reviewers").mkdir(parents=True, exist_ok=True)
        return egm

    def put(self, egm, name, at, text="findings"):
        path = egm / "reviewers" / name
        path.write_text(text, encoding="utf-8")
        os.utime(path, (BASE_TS + at, BASE_TS + at))
        return path

    def two_runs(self):
        return [ev("phase", 0, phase="draft"),
                start(10, "egm:egm-design"), finish(20, "egm:egm-design", "d-1", "answer one"),
                start(100, "egm:egm-design"), finish(110, "egm:egm-design", "d-2", None)]

    def test_result_file_window(self):
        egm = self.reviewer_dir()
        events = self.two_runs()
        self.put(egm, "draft-egm-design-5.md", 5, "too early")   # before the first start
        self.put(egm, "draft-egm-design-6.md", 120, "second run")  # after the next start
        first, second = build(events, egm)
        self.assertEqual((first["result"], first["result_source"], first["result_file"]),
                         ("answer one", "answer", None))
        self.assertEqual((second["result"], second["result_source"], second["result_file"]),
                         ("second run", "file", "draft-egm-design-6.md"))
        self.put(egm, "draft-egm-design-5-2.md", 30, "first run")
        self.put(egm, "draft-egm-design-7.md", 40, "later in window")
        first, second = build(events, egm)
        self.assertEqual((first["result"], first["result_source"], first["result_file"],
                          first["excerpt"]),
                         ("first run", "file", "draft-egm-design-5-2.md", False))
        self.assertEqual(second["result_file"], "draft-egm-design-6.md")

    def test_result_file_ignored_names(self):
        egm = self.reviewer_dir()
        events = [ev("phase", 0, phase="review"), start(10, "egm:egm-style"),
                  finish(20, "egm:egm-style", "s-1", None), start(30, "Explore")]
        target = self.root / "outside.md"
        target.write_text("SYMLINKED")
        link = egm / "reviewers" / "review-egm-style-8.md"
        link.symlink_to(target)
        os.utime(link, (BASE_TS + 15, BASE_TS + 15), follow_symlinks=False)
        self.put(egm, "review-egm-style.md", 15, "no stage number")
        self.put(egm, "notes.md", 15, "not a reviewer file")
        self.put(egm, "draft-egm-style-5.md", 15, "other phase")
        self.put(egm, "review-egm-design-8.md", 15, "other reviewer")
        (egm / "reviewers" / "review-egm-style-9.md").mkdir()
        os.utime(egm / "reviewers" / "review-egm-style-9.md", (BASE_TS + 15, BASE_TS + 15))
        self.put(egm, "review-Explore-1.md", 35, "not an egm type")
        style, explore = build(events, egm)
        self.assertEqual((style["result"], style["result_source"]), (None, None))
        self.assertEqual(explore["result"], None)

    def test_result_file_redacted_and_cut(self):
        egm = self.reviewer_dir()
        events = [ev("phase", 0, phase="brainstorm"), start(10, "egm:egm-zoom-out", parent=SYNTH),
                  finish(20, "egm:egm-zoom-out", "z-1", None)]
        self.put(egm, "brainstorm-egm-zoom-out-1.md", 25,
                 "Finding: token=hunter2 leaked. " + "word " * 1000)
        (item,) = build(events, egm)
        self.assertNotIn("hunter2", item["result"])
        self.assertIn("token=[redacted]", item["result"])
        self.assertEqual(len(item["result"]), verk_live.RESULT_MAX)
        self.assertTrue(item["result"].endswith("\u2026"))
        self.assertTrue(item["excerpt"])

    def test_excerpt_flag(self):
        events = [start(1, "Explore"), finish(2, "Explore", "a", "x" * 799 + "\u2026"),
                  start(3, "Explore"), finish(4, "Explore", "b", "short answer")]
        long_, short = build(events)
        self.assertEqual((long_["excerpt"], long_["result_source"]), (True, "answer"))
        self.assertEqual((short["excerpt"], short["result"]), (False, "short answer"))

    def test_key_stable_when_old_events_go(self):
        events = [start(1, "Explore", description="old"), finish(2, "Explore", "o", "x"),
                  ev("phase", 3, phase="review"), start(4, "Explore", description="a"),
                  start(4, "Explore", description="b"), start(5, SYNTH, description="c")]
        full = {i["description"]: i["key"] for i in build(events)}
        cut = {i["description"]: i["key"] for i in build(events[3:])}
        self.assertEqual(set(cut), {"a", "b", "c"})
        for name in cut:
            self.assertEqual(cut[name], full[name])
        self.assertNotEqual(full["a"], full["b"])
        for key in full.values():
            self.assertRegex(key, r"^[0-9a-f]{10}$")

    def test_cap_at_300(self):
        f = self.fixture(phase="implement")
        lines = [json.dumps(ev("agent_started", i, agent_type="Explore", parent_type=None,
                                description=f"a{i}", prompt="p")) for i in range(305)]
        f.write(".verk/events.jsonl", "\n".join(lines) + "\n")
        snap = f.snap()
        agents = snap["agents"]
        self.assertEqual((len(agents["items"]), agents["truncated"]), (300, True))
        self.assertEqual(agents["items"][0]["description"], "a5")
        self.assertEqual(agents["items"][-1]["description"], "a304")
        self.assertEqual(snap["open_agents"], 305)
        self.assertFalse(self.fixture("small").snap()["agents"]["truncated"])

    def test_runs_payload_has_no_agents(self):
        f = self.fixture(phase="brainstorm")
        events = [ev("phase", 0, phase="brainstorm"), start(10, SYNTH),
                  start(11, "egm:egm-design", parent=SYNTH), finish(12, SYNTH, "s-1", "waiting"),
                  start(13, "Explore"), start(14, "Plan"), finish(15, "Plan", "p-1", "plan")]
        f.write(".verk/events.jsonl", "".join(json.dumps(e) + "\n" for e in events))
        f.register(self.home)
        port = self.start()
        run = self.get_json(port, "/api/runs")["runs"][0]
        self.assertNotIn("agents", run)
        snap = self.get_json(port, f"/api/runs/{f.run_id}")
        states = [i["state"] for i in snap["agents"]["items"]]
        self.assertEqual(states, ["waiting", "running", "running", "done"])
        self.assertEqual(run["open_agents"], 3)
        self.assertEqual(snap["open_agents"], 3)
        self.assertNotIn("agents", verk_live.summary(snap))
        self.assertNotIn("agents", verk_live.snapshot(f.repo, time.time(), agents=False))


# ---------------------------------------------------------------- lifecycle

class LifecycleTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name) / "home"
        empty_bin = Path(self.tmp.name) / "bin"
        empty_bin.mkdir()
        self.env = dict(os.environ, VERK_HOME=str(self.home), PATH=str(empty_bin))
        self.env.pop("VERK_CONTAINER", None)

    def tearDown(self):
        self.live("stop")
        self.tmp.cleanup()

    def live(self, *args):
        return subprocess.run([sys.executable, str(SCRIPT), "live", *args], env=self.env,
                              capture_output=True, text=True, timeout=30)

    def test_start_reuse_stop(self):
        first = self.live("--port", "0")
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertEqual(len(first.stdout.strip().splitlines()), 1)
        info = json.loads(first.stdout)
        self.assertFalse(info["reused"])
        live = json.loads((self.home / "live.json").read_text())
        self.assertEqual(info, {"url": f"http://127.0.0.1:{live['port']}", "pid": live["pid"],
                                "reused": False})
        self.assertEqual(live["host"], "127.0.0.1")
        again = self.live("--port", str(live["port"]))
        self.assertEqual(again.returncode, 0, again.stderr)
        self.assertEqual(json.loads(again.stdout),
                         {"url": info["url"], "pid": live["pid"], "reused": True})
        self.assertEqual(self.live("stop").stdout.strip(), "stopped")
        self.assertEqual(self.live("stop").stdout.strip(), "not-running")

    def test_port_used_by_another_program(self):
        other = http.server.HTTPServer(("127.0.0.1", 0), BigHandler)
        thread = threading.Thread(target=other.serve_forever, daemon=True)
        thread.start()
        try:
            port = str(other.server_address[1])
            proc = self.live("--port", port)
            self.assertEqual(proc.returncode, 1)
            self.assertIn(f"port {port} is in use by another program; pass --port", proc.stderr)
            proc = self.live("--foreground", "--port", port)
            self.assertEqual(proc.returncode, 1)
            self.assertIn("in use", proc.stderr)
        finally:
            other.shutdown()
            other.server_close()

    def test_stop_without_server(self):
        self.assertEqual(self.live("stop").stdout.strip(), "not-running")
