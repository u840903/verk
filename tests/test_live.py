"""Tests for the live view: state v3, run index, event log, hooks, snapshot,
server and lifecycle. Run: python3 -m unittest discover -s tests -p 'test_live.py'

No test touches the real ~/.verk (VERK_HOME points to a temp folder) or a
real docker (PATH never contains one, except the fake in FederationTest).
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from test_verk import SCRIPT, RepoTest, sh

SCRIPTS = SCRIPT.parent
sys.path.insert(0, str(SCRIPTS))

import verk  # noqa: E402

ROOT = SCRIPTS.parent


def PHASE1_READ(repo):
    out = []
    for line in (repo / '.verk/events.jsonl').read_text().splitlines():
        try:
            out.append(json.loads(line))
        except ValueError:
            pass
    return out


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
        events = PHASE1_READ(self.repo)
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
