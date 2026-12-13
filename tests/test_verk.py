"""Unit tests for scripts/verk.py. Run: python3 -m unittest discover -s tests"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "verk.py"


def sh(cwd, *args):
    subprocess.run(args, cwd=cwd, check=True, capture_output=True, text=True)


class RepoTest(unittest.TestCase):
    """Each test gets a temp git repo as cwd and a fake plugin registry."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = Path(self.tmp.name) / "repo"
        self.repo.mkdir()
        sh(self.repo, "git", "init", "-q", "-b", "main")
        sh(self.repo, "git", "config", "user.email", "t@example.com")
        sh(self.repo, "git", "config", "user.name", "Test")
        self.registry = Path(self.tmp.name) / "installed_plugins.json"
        self.write_registry({})
        self.home = Path(self.tmp.name) / "verk-home"

    def tearDown(self):
        self.tmp.cleanup()

    def write_registry(self, plugins):
        self.registry.write_text(json.dumps({"version": 2, "plugins": plugins}))

    def env(self, **extra):
        """The environment for verk.py: a fake registry and a temp VERK_HOME, so
        tests never touch ~/.verk, and no container or session variables."""
        env = dict(os.environ, VERK_PLUGINS_FILE=str(self.registry), VERK_HOME=str(self.home))
        env.pop("VERK_CONTAINER", None)
        env.pop("CLAUDE_CODE_SESSION_ID", None)
        env.update(extra)
        return env

    def run_verk(self, *args, expect=0):
        proc = subprocess.run([sys.executable, str(SCRIPT), *args], cwd=self.repo,
                              capture_output=True, text=True, env=self.env())
        if expect is not None:
            self.assertEqual(proc.returncode, expect, proc.stdout + proc.stderr)
        return proc

    def out(self, *args, expect=0):
        return self.run_verk(*args, expect=expect).stdout.strip()

    def commit(self, path, text="x", msg="c"):
        target = self.repo / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text)
        sh(self.repo, "git", "add", path)
        sh(self.repo, "git", "commit", "-q", "-m", msg)

    def init_state(self, slug="demo", kind="empty"):
        return self.run_verk("state", "init", "--slug", slug, "--kind", kind,
                             "--base-branch", "main", "--egm-root", "/egm",
                             "--egm-version", "0.2.0")

    def state(self):
        return json.loads((self.repo / ".verk/state.json").read_text())

    def write_doc(self, checks, slug="demo", **extra):
        doc = self.repo / "docs" / "designs" / f"{slug}.md"
        doc.parent.mkdir(parents=True, exist_ok=True)
        block = json.dumps({"checks": checks, **extra}, indent=2)
        doc.write_text(f"# Demo\n\n### Verification Plan\n\n```json\n{block}\n```\n")
        return doc


class LocateTest(RepoTest):
    def entry(self, scope="user", version="1.0", project=None, path="/plugins/x"):
        e = {"scope": scope, "installPath": path, "version": version}
        if project:
            e["projectPath"] = project
        return e

    def test_found(self):
        self.write_registry({"egm@egm": [self.entry(path="/p/egm")]})
        self.assertEqual(json.loads(self.out("locate", "egm")),
                         {"root": "/p/egm", "version": "1.0"})

    def test_missing(self):
        self.run_verk("locate", "egm", expect=2)

    def test_prefers_exact_key(self):
        self.write_registry({"egm@other": [self.entry(path="/other")],
                             "egm@egm": [self.entry(path="/exact")]})
        self.assertEqual(json.loads(self.out("locate", "egm"))["root"], "/exact")

    def test_project_scope_matching(self):
        self.write_registry({"egm@egm": [self.entry(path="/user"),
                                         self.entry("project", project=str(self.repo), path="/proj")]})
        self.assertEqual(json.loads(self.out("locate", "egm"))["root"], "/proj")

    def test_project_scope_other_project_only(self):
        self.write_registry({"egm@egm": [self.entry("project", project="/elsewhere")]})
        self.run_verk("locate", "egm", expect=2)

    def test_local_scope(self):
        self.write_registry({"egm@egm": [self.entry("local", project=str(self.repo), path="/local")]})
        self.assertEqual(json.loads(self.out("locate", "egm"))["root"], "/local")


class RepoKindTest(RepoTest):
    def test_no_commits(self):
        self.assertEqual(self.out("repo-kind"), "empty")

    def test_allowed_files(self):
        for f in ("README.md", "LICENSE", ".gitignore", ".github/workflows/x.yml"):
            self.commit(f)
        self.assertEqual(self.out("repo-kind"), "empty")

    def test_nested_readme_is_existing(self):
        self.commit("docs/README.md")
        self.assertEqual(self.out("repo-kind"), "existing")

    def test_code_is_existing(self):
        self.commit("main.py")
        self.assertEqual(self.out("repo-kind"), "existing")


class SlugTest(RepoTest):
    def test_punctuation(self):
        self.assertEqual(self.out("slug", "A CLI: CSV -> JSON!"), "a-cli-csv-json")

    def test_length_cut_at_dash(self):
        slug = self.out("slug", "one two three four five six seven eight nine ten")
        self.assertLessEqual(len(slug), 40)
        self.assertFalse(slug.endswith("-"))
        self.assertEqual(slug, "one-two-three-four-five-six-seven-eight")

    def test_local_clash(self):
        self.commit("README.md")
        sh(self.repo, "git", "branch", "verk/demo")
        self.assertEqual(self.out("slug", "demo"), "demo-2")


class StateTest(RepoTest):
    def test_init_values(self):
        self.init_state()
        s = self.state()
        self.assertEqual(s["phase"], "preflight")
        self.assertEqual(s["branch"], "verk/demo")
        self.assertEqual(s["design_doc"], "docs/designs/demo.md")
        self.assertEqual((s["round"], s["round_cap"], s["repeat_count"]), (1, 10, 0))
        self.assertIsNone(s["test_count"])
        self.assertIsNone(s["conventions"])
        self.assertEqual(s["hints"], [])
        self.assertEqual((s["version"], s["kind"], s["mode"]), (3, "empty", "build"))
        self.assertEqual(s["decisions_file"], "docs/designs/demo.decisions.md")
        self.assertIsNone(s["baseline"])

    def test_init_kind(self):
        self.init_state(kind="existing")
        self.assertEqual(self.state()["kind"], "existing")

    def test_v1_state_loads_with_defaults(self):
        self.init_state()
        old = self.state()
        for key in ("kind", "decisions_file", "mode", "baseline", "harness_commit"):
            del old[key]
        old["version"] = 1
        (self.repo / ".verk/state.json").write_text(json.dumps(old))
        s = json.loads(self.out("state", "get"))
        self.assertEqual((s["kind"], s["decisions_file"], s["mode"]),
                         ("empty", "DECISIONS.md", "build"))

    def test_set_freeze_picks_mode(self):
        self.commit("README.md")
        self.init_state(kind="existing")
        self.write_doc([{"id": "tests", "command": "true", "baseline": True}])
        self.run_verk("state", "set-freeze")
        self.assertEqual(self.state()["mode"], "build")
        self.write_doc([{"id": "tests", "command": "true", "baseline": True},
                        {"id": "m", "command": "echo 1",
                         "metric": {"regex": "(\\d+)", "goal": "lower", "target": 5}}],
                       harness=["bench/"])
        self.run_verk("state", "set-freeze")
        self.assertEqual(self.state()["mode"], "harness")

    def test_get_without_state(self):
        self.run_verk("state", "get", expect=3)

    def test_set_phase(self):
        self.init_state()
        self.run_verk("state", "set", "phase=draft")
        self.assertEqual(self.state()["phase"], "draft")
        self.run_verk("state", "set", "phase=bogus", expect=1)
        self.run_verk("state", "set", "round=5", expect=1)

    def test_set_freeze(self):
        self.commit("README.md")
        self.init_state()
        self.run_verk("state", "set-freeze")
        sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=self.repo,
                             capture_output=True, text=True).stdout.strip()
        self.assertEqual(self.state()["freeze_commit"], sha)
        self.assertEqual(self.state()["round_commit"], sha)

    def test_stall_answers(self):
        self.init_state()
        self.run_verk("state", "set-stall", "repeat", "x")
        self.assertEqual(self.state()["stall"], {"reason": "repeat", "detail": "x"})
        self.run_verk("state", "answer-stall", "hint", "try uv")
        s = self.state()
        self.assertEqual((s["hints"], s["repeat_count"], s["stall"], s["round_cap"]),
                         (["try uv"], 0, None, 10))
        self.run_verk("state", "set-stall", "cap")
        self.run_verk("state", "answer-stall", "more")
        self.assertEqual((self.state()["round_cap"], self.state()["stall"]), (15, None))
        self.run_verk("state", "set-stall", "egm:review", "zoom-out")
        self.run_verk("state", "answer-stall", "retry")
        self.assertIsNone(self.state()["stall"])
        self.run_verk("state", "answer-stall", "stop")
        self.assertEqual(self.state()["phase"], "stopped")

    def test_hint_needs_text(self):
        self.init_state()
        self.run_verk("state", "answer-stall", "hint", expect=1)


class CheckPlanTest(RepoTest):
    def setUp(self):
        super().setUp()
        self.init_state()

    def test_valid(self):
        self.write_doc([{"id": "tests", "command": "true", "count_regex": r"(\d+) passed"}])
        self.assertEqual(self.out("check-plan"), "ok")

    def test_missing_block(self):
        doc = self.repo / "docs/designs/demo.md"
        doc.parent.mkdir(parents=True)
        doc.write_text("# Demo\n\n### Verification Plan\n\nnone\n")
        self.run_verk("check-plan", expect=1)

    def test_invalid_json(self):
        doc = self.repo / "docs/designs/demo.md"
        doc.parent.mkdir(parents=True)
        doc.write_text("### Verification Plan\n\n```json\n{bad\n```\n")
        self.assertIn("not valid JSON", self.run_verk("check-plan", expect=1).stderr)

    def test_duplicate_id(self):
        self.write_doc([{"id": "tests", "command": "true"}, {"id": "tests", "command": "true"}])
        self.assertIn("duplicate", self.out("check-plan", expect=1))

    def test_no_tests_check(self):
        self.write_doc([{"id": "run", "command": "true"}])
        self.assertIn("tests", self.out("check-plan", expect=1))

    def test_bad_regex(self):
        self.write_doc([{"id": "tests", "command": "true", "count_regex": "(unclosed"}])
        self.assertIn("count_regex", self.out("check-plan", expect=1))

    def errors(self, checks, kind=None, **extra):
        self.write_doc(checks, **extra)
        args = ["check-plan"] + (["--kind", kind] if kind else [])
        proc = self.run_verk(*args, expect=None)
        if proc.returncode == 0:
            return []
        return json.loads(proc.stdout)["errors"]

    TESTS = {"id": "tests", "command": "true"}
    BASE = {"id": "tests", "command": "true", "baseline": True}

    @staticmethod
    def metric(**m):
        return {"id": "m", "command": "echo 1",
                "metric": {"regex": "(\\d+)", "goal": "lower", **m}}

    def test_manual_check(self):
        self.assertEqual(self.errors([self.TESTS, {"id": "look", "manual": "open it"}]), [])
        self.assertTrue(self.errors([self.TESTS, {"id": "look", "manual": "x", "command": "y"}]))
        self.assertTrue(self.errors([self.TESTS, {"id": "look"}]))
        self.assertTrue(self.errors([self.TESTS, {"id": "look", "manual": "x", "baseline": True}]))
        self.assertTrue(self.errors([self.TESTS, {"id": "tests-eye", "manual": "x"}]))
        self.assertTrue(self.errors([{"id": "tests", "manual": "x"}]))

    def test_fail_regex(self):
        ok = dict(self.BASE, fail_regex="^FAILED (\\S+)")
        self.assertEqual(self.errors([ok], kind="existing"), [])
        self.assertTrue(self.errors([dict(self.TESTS, fail_regex="(x)")], kind="existing"))
        self.assertTrue(self.errors([dict(self.BASE, fail_regex="no group")], kind="existing"))

    def test_metric_rules(self):
        self.assertEqual(self.errors([self.TESTS, self.metric(target=5)]), [])
        self.assertEqual(self.errors([self.BASE, self.metric(improve_pct=20, runs=5)],
                                     kind="existing"), [])
        for bad in (dict(target=5, improve_pct=5), dict(), dict(target="5"),
                    dict(improve_pct=100), dict(target=5, runs=0), dict(target=5, runs=21)):
            self.assertTrue(self.errors([self.TESTS, self.metric(**bad)]), bad)
        m = self.metric(target=5)
        m["metric"]["goal"] = "faster"
        self.assertTrue(self.errors([self.TESTS, m]))
        m = self.metric(target=5)
        m["metric"]["regex"] = "\\d+"
        self.assertTrue(self.errors([self.TESTS, m]))

    def test_scope_and_harness(self):
        self.assertEqual(self.errors([self.TESTS], scope=["src/"]), [])
        self.assertTrue(self.errors([self.TESTS], scope=[]))
        self.assertTrue(self.errors([self.TESTS], scope=["../x"]))
        self.assertTrue(self.errors([self.TESTS], scope=["/abs"]))
        self.assertTrue(self.errors([self.BASE], kind="existing", harness=["bench/"]))
        self.assertEqual(self.errors([self.BASE, self.metric(target=5)], kind="existing",
                                     harness=["bench/"]), [])

    def test_kind_rules(self):
        self.assertTrue(self.errors([self.TESTS], kind="existing"))
        self.assertTrue(self.errors([self.BASE], kind="empty"))
        self.assertTrue(self.errors([self.TESTS, self.metric(improve_pct=10)], kind="empty"))
        self.assertTrue(self.errors([self.TESTS, self.metric(target=1)], kind="empty",
                                    harness=["bench/"]))

    def test_kind_from_state(self):
        self.init_state(kind="existing")
        self.assertTrue(self.errors([self.TESTS]))


class VerifyTest(RepoTest):
    def setUp(self):
        super().setUp()
        self.init_state()

    def verify(self):
        self.out("verify", ".verk/rounds/1/verify.json")
        return json.loads((self.repo / ".verk/rounds/1/verify.json").read_text())

    def test_pass_and_fail(self):
        self.write_doc([{"id": "tests", "command": "echo '3 passed'", "count_regex": r"(\d+) passed"},
                        {"id": "run", "command": "echo boom >&2; exit 4"}])
        report = self.verify()
        self.assertEqual(report["round"], 1)
        self.assertEqual(report["test_count"], 3)
        tests, run = report["checks"]
        self.assertTrue(tests["passed"])
        self.assertEqual((run["passed"], run["exit_code"], run["first_error_line"]), (False, 4, "boom"))

    def test_count_sums_across_tests_checks(self):
        self.write_doc([{"id": "tests-a", "command": "echo '2 passed'", "count_regex": r"(\d+) passed"},
                        {"id": "tests-b", "command": "echo '5 passed'", "count_regex": r"(\d+) passed"}])
        self.assertEqual(self.verify()["test_count"], 7)

    def test_no_count_regex(self):
        self.write_doc([{"id": "tests", "command": "true"}])
        self.assertIsNone(self.verify()["test_count"])

    def test_timeout(self):
        self.write_doc([{"id": "tests", "command": "sleep 5", "timeout_s": 1}])
        check = self.verify()["checks"][0]
        self.assertEqual((check["exit_code"], check["first_error_line"]), (-1, "timeout"))

    def test_first_error_line_fallbacks(self):
        self.write_doc([{"id": "tests", "command": "echo ok; echo 'AssertionError: no'; exit 1"},
                        {"id": "quiet", "command": "exit 2"}])
        a, b = self.verify()["checks"]
        self.assertEqual(a["first_error_line"], "AssertionError: no")
        self.assertEqual(b["first_error_line"], "exit 2")

    def test_plan_file_without_state(self):
        (self.repo / ".verk/state.json").unlink()
        plan = self.repo / "probe.json"
        plan.write_text(json.dumps({"checks": [{"id": "build", "command": "true"},
                                               {"id": "test", "command": "exit 3"}]}))
        self.assertEqual(self.out("verify", "--plan", str(plan), "out.json"), "failed")
        report = json.loads((self.repo / "out.json").read_text())
        self.assertEqual(report["round"], "probe")
        self.assertEqual([c["passed"] for c in report["checks"]], [True, False])

    def test_manual_skipped(self):
        self.write_doc([{"id": "tests", "command": "true"},
                        {"id": "look", "manual": "touch should-not-exist"}])
        look = self.verify()["checks"][1]
        self.assertEqual((look["manual"], look["passed"]), (True, True))
        self.assertFalse((self.repo / "should-not-exist").exists())

    def test_metric_absolute_target_median(self):
        counter = self.repo / "n"
        counter.write_text("0")
        # Prints 1, 9, 3 on successive runs: median 3.
        cmd = ("n=$(cat n); n=$((n+1)); echo $n > n; "
               "case $n in 1) echo 'ms=1';; 2) echo 'ms=9';; *) echo 'ms=3';; esac")
        self.write_doc([{"id": "tests", "command": "true"},
                        {"id": "lat", "command": cmd,
                         "metric": {"regex": "ms=([0-9.]+)", "goal": "lower", "target": 4}}])
        m = self.verify()["checks"][1]
        self.assertEqual((m["values"], m["median"], m["passed"]), ([1.0, 9.0, 3.0], 3.0, True))

    def test_metric_miss(self):
        self.write_doc([{"id": "tests", "command": "true"},
                        {"id": "fps", "command": "echo fps=50",
                         "metric": {"regex": "fps=(\\d+)", "goal": "higher", "target": 60, "runs": 1}}])
        m = self.verify()["checks"][1]
        self.assertEqual((m["passed"], m["metric_miss"]), (False, True))
        self.assertIn("misses target", m["first_error_line"])

    def test_metric_no_match_is_not_a_miss(self):
        self.write_doc([{"id": "tests", "command": "true"},
                        {"id": "fps", "command": "echo nothing",
                         "metric": {"regex": "fps=(\\d+)", "goal": "higher", "target": 60}}])
        m = self.verify()["checks"][1]
        self.assertEqual((m["passed"], m["metric_miss"]), (False, False))
        self.assertIn("no metric value", m["first_error_line"])

    def test_doc_modified_after_freeze(self):
        doc = self.write_doc([{"id": "tests", "command": "true"}])
        sh(self.repo, "git", "add", ".")
        sh(self.repo, "git", "commit", "-q", "-m", "freeze")
        self.run_verk("state", "set-freeze")
        self.assertTrue(self.verify()["doc_unchanged"])
        doc.write_text(doc.read_text() + "\nedited\n")
        self.assertFalse(self.verify()["doc_unchanged"])


class ExistingRepoTest(RepoTest):
    """Freeze, baseline and later rounds in an existing repo."""

    def setUp(self):
        super().setUp()
        self.commit("app.py", "v1")
        self.init_state(kind="existing")

    def freeze(self, checks, **extra):
        self.write_doc(checks, **extra)
        sh(self.repo, "git", "add", "docs")
        sh(self.repo, "git", "commit", "-q", "-m", "docs: design")
        self.run_verk("state", "set-freeze")

    def verify(self, n=1):
        self.out("verify", f".verk/rounds/{n}/verify.json", expect=None)
        return json.loads((self.repo / f".verk/rounds/{n}/verify.json").read_text())

    # A fake test runner: prints FAILED lines from the file 'failing'.
    SUITE = {"id": "tests", "baseline": True, "fail_regex": "^FAILED (\\S+)",
             "count_regex": "(\\d+) ran",
             "command": "echo '4 ran'; f=$(cat failing 2>/dev/null); "
                        "for t in $f; do echo FAILED $t; done; test -z \"$f\""}

    def test_baseline_skipped_when_empty(self):
        state = self.state()
        state["kind"] = "empty"
        (self.repo / ".verk/state.json").write_text(json.dumps(state))
        self.assertEqual(self.out("baseline"), "skipped")

    def test_baseline_refuses_off_freeze(self):
        self.freeze([self.SUITE])
        self.commit("app.py", "v2")
        self.assertIn("freeze commit", self.run_verk("baseline", expect=1).stderr)

    def test_baseline_records_and_old_failures_pass(self):
        (self.repo / "failing").write_text("test_old")
        self.freeze([self.SUITE])
        base = json.loads(self.out("baseline"))
        self.assertEqual(base["checks"]["tests"], {"passed": False, "failed_ids": ["test_old"]})
        self.assertEqual(self.state()["test_count"], 4)
        self.assertTrue((self.repo / ".verk/rounds/0/verify.json").exists())
        # Same old failure: passes.
        self.assertTrue(self.verify()["checks"][0]["passed"])
        # A new failure: fails and is named.
        (self.repo / "failing").write_text("test_old test_new")
        check = self.verify()["checks"][0]
        self.assertFalse(check["passed"])
        self.assertEqual(check["new_failed_ids"], ["test_new"])
        self.assertEqual(check["first_error_line"], "new failures: test_new")

    def test_failing_without_ids_after_baseline_fails(self):
        (self.repo / "failing").write_text("test_old")
        self.freeze([self.SUITE])
        self.out("baseline")
        suite = dict(self.SUITE, command="echo crash >&2; exit 2")
        self.write_doc([suite])  # the doc edit is caught separately; check judging here
        self.assertFalse(self.verify()["checks"][0]["passed"])

    def test_known_failing_without_fail_regex(self):
        self.freeze([{"id": "tests", "baseline": True, "command": "exit 1"}])
        base = json.loads(self.out("baseline"))
        self.assertIsNone(base["checks"]["tests"]["failed_ids"])
        check = self.verify()["checks"][0]
        self.assertEqual((check["passed"], check.get("known_failing")), (True, True))

    def test_baseline_that_passed_must_keep_passing(self):
        self.freeze([{"id": "tests", "baseline": True, "command": "test ! -f broken"}])
        self.out("baseline")
        (self.repo / "broken").write_text("")
        self.assertFalse(self.verify()["checks"][0]["passed"])

    def test_improve_pct_against_baseline(self):
        (self.repo / "ms").write_text("10")
        metric = {"id": "lat", "command": "echo ms=$(cat ms)",
                  "metric": {"regex": "ms=(\\d+)", "goal": "lower", "improve_pct": 20, "runs": 1}}
        self.freeze([dict(self.SUITE), metric])
        self.assertEqual(json.loads(self.out("baseline"))["metrics"], {"lat": 10.0})
        (self.repo / "ms").write_text("9")
        m = self.verify()["checks"][1]
        self.assertEqual((m["target_value"], m["passed"], m["metric_miss"]), (8.0, False, True))
        (self.repo / "ms").write_text("8")
        self.assertTrue(self.verify()["checks"][1]["passed"])

    def test_improve_pct_without_value_or_harness_errors(self):
        metric = {"id": "lat", "command": "echo none",
                  "metric": {"regex": "ms=(\\d+)", "goal": "lower", "improve_pct": 20, "runs": 1}}
        self.freeze([dict(self.SUITE), metric])
        self.assertIn("no baseline value", self.run_verk("baseline", expect=1).stderr)

    def test_out_of_scope(self):
        self.freeze([{"id": "tests", "baseline": True, "command": "true"}], scope=["pkg/"])
        self.out("baseline")
        self.commit("pkg/a.py")
        self.commit("docs/designs/demo.decisions.md")
        self.assertEqual(self.verify()["out_of_scope"], [])
        self.commit("other/b.py")
        self.assertEqual(self.verify()["out_of_scope"], ["other/b.py"])

    def harness_plan(self):
        bench = {"id": "lat", "command": "test -f bench/run && echo ms=$(cat ms)",
                 "metric": {"regex": "ms=(\\d+)", "goal": "lower", "improve_pct": 20, "runs": 1}}
        new_tests = {"id": "tests-new", "command": "exit 1"}
        return [{"id": "tests", "baseline": True, "command": "true"}, bench, new_tests]

    def test_harness_mode_flow(self):
        (self.repo / "ms").write_text("10")
        self.freeze(self.harness_plan(), harness=["bench/"])
        self.assertEqual(self.state()["mode"], "harness")
        self.assertEqual(json.loads(self.out("baseline"))["metrics"], {"lat": None})
        # Harness round: builds bench/ only. New tests aren't counted yet.
        self.commit("bench/run")
        report = self.verify()
        self.assertEqual(report["out_of_scope"], [])
        self.assertFalse(report["checks"][2]["counted"])
        self.assertEqual(self.out("stall", ".verk/rounds/1/verify.json"), "continue")
        s = self.state()
        self.assertEqual((s["mode"], s["baseline"]["metrics"]["lat"]), ("build", 10.0))
        self.assertIsNotNone(s["harness_commit"])
        # Build mode: editing the harness is caught.
        self.commit("bench/run", "changed")
        self.assertTrue(self.verify(2)["harness_modified"])

    def test_harness_round_outside_harness_is_out_of_scope(self):
        self.freeze(self.harness_plan(), harness=["bench/"])
        self.out("baseline")
        self.commit("bench/run")
        self.commit("app.py", "optimized too early")
        self.assertEqual(self.verify()["out_of_scope"], ["app.py"])


class StopHookTest(RepoTest):
    """The Stop hook blocks only the session running an unattended phase."""

    def setUp(self):
        super().setUp()
        self.commit("README.md")
        self.init_state()

    def hook(self, session="s1", cwd=None, raw=None):
        env = self.env()
        stdin = raw if raw is not None else json.dumps(
            {"session_id": session, "cwd": str(cwd or self.repo),
             "hook_event_name": "Stop", "stop_hook_active": False})
        proc = subprocess.run([sys.executable, str(SCRIPT), "stop-hook"], cwd=self.tmp.name,
                              input=stdin, capture_output=True, text=True, env=env)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return json.loads(proc.stdout) if proc.stdout.strip() else None

    def take_over(self, phase="draft", session="s1"):
        self.run_verk("state", "set-session", session)
        self.run_verk("state", "set", f"phase={phase}")

    def test_blocks_owner_in_unattended_phases(self):
        for phase in ("draft", "review", "freeze", "implement", "pr"):
            self.take_over(phase)
            out = self.hook()
            self.assertEqual(out["decision"], "block", phase)
            self.assertIn(phase, out["reason"])
            # Paths must be absolute: the session's cwd is the target repo.
            self.assertIn(str(SCRIPT.parent.parent / "skills/verk/references/gates.md"), out["reason"])
            self.assertIn(f"python3 {SCRIPT} state set-stall", out["reason"])

    def test_lets_attended_and_finished_phases_end(self):
        for phase in ("preflight", "brainstorm", "done", "stopped"):
            self.take_over(phase)
            self.assertIsNone(self.hook(), phase)

    def test_other_session_never_blocked(self):
        self.take_over()
        self.assertIsNone(self.hook(session="s2"))

    def test_no_session_recorded(self):
        self.run_verk("state", "set", "phase=implement")
        self.assertIsNone(self.hook())

    def test_open_stall_lets_turn_end(self):
        self.take_over("implement")
        self.run_verk("state", "set-stall", "repeat", "x")
        self.assertIsNone(self.hook())

    def test_subdirectory_cwd(self):
        self.take_over()
        (self.repo / "src").mkdir()
        self.assertEqual(self.hook(cwd=self.repo / "src")["decision"], "block")

    def test_no_state_or_not_a_repo(self):
        (self.repo / ".verk/state.json").unlink()
        self.assertIsNone(self.hook())
        self.assertIsNone(self.hook(cwd=self.tmp.name))

    def test_bad_input_never_blocks(self):
        self.take_over()
        self.assertIsNone(self.hook(raw="not json"))
        (self.repo / ".verk/state.json").write_text("{broken")
        self.assertIsNone(self.hook())

    def test_set_session_from_env_and_placeholder(self):
        env = self.env(CLAUDE_CODE_SESSION_ID="env-id")
        subprocess.run([sys.executable, str(SCRIPT), "state", "set-session"], cwd=self.repo,
                       env=env, check=True, capture_output=True)
        self.assertEqual(self.state()["session_id"], "env-id")
        # An unsubstituted ${CLAUDE_SESSION_ID} falls back to the env var.
        subprocess.run([sys.executable, str(SCRIPT), "state", "set-session", "${CLAUDE_SESSION_ID}"],
                       cwd=self.repo, env=env, check=True, capture_output=True)
        self.assertEqual(self.state()["session_id"], "env-id")


class AgentDefinitionTest(unittest.TestCase):
    """The researcher reads the web, so it must not be able to change anything."""

    ROOT = SCRIPT.parent.parent

    def tools(self, name):
        text = (self.ROOT / "agents" / f"{name}.md").read_text()
        line = next(l for l in text.split("---")[1].splitlines() if l.startswith("tools:"))
        return {t.strip() for t in line.split(":", 1)[1].strip(" []").split(",")}

    def test_researcher_is_read_only(self):
        tools = self.tools("verk-researcher")
        self.assertTrue({"WebSearch", "WebFetch"} <= tools)
        self.assertFalse(tools & {"Bash", "Write", "Edit", "NotebookEdit", "Agent"})

    def test_implementer_has_no_web_tools(self):
        self.assertFalse(self.tools("verk-implementer") & {"WebSearch", "WebFetch"})

    def test_both_agents_registered(self):
        manifest = json.loads((self.ROOT / ".claude-plugin/plugin.json").read_text())
        self.assertEqual(sorted(manifest["agents"]),
                         ["./agents/verk-implementer.md", "./agents/verk-researcher.md"])


class StallTest(RepoTest):
    def setUp(self):
        super().setUp()
        self.commit("README.md")
        self.init_state()

    def report(self, checks=(), test_count=None, doc_unchanged=True):
        path = self.repo / ".verk" / "r.json"
        path.write_text(json.dumps({"round": 1, "doc_unchanged": doc_unchanged,
                                    "test_count": test_count, "checks": list(checks)}))
        return self.out("stall", str(path))

    @staticmethod
    def fail(cid="tests", line="Error at /tmp/x/a.py:12 in 0a1b2c3d4e", code=1):
        return {"id": cid, "passed": False, "exit_code": code, "first_error_line": line}

    def test_normalization(self):
        self.report([self.fail()])
        self.assertEqual(self.state()["last_fingerprints"], ["tests|1|Error at <path> in <hex>"])
        self.report([self.fail(line="Error   at /var/y/b.py:99 in ffffffffff")])
        self.assertEqual(self.state()["repeat_count"], 2)

    def test_pass(self):
        self.assertEqual(self.report([{"id": "tests", "passed": True, "exit_code": 0}], 4), "pass")
        s = self.state()
        self.assertEqual((s["round"], s["test_count"]), (2, 4))

    def test_continue_then_repeat_stall(self):
        self.assertEqual(self.report([self.fail()]), "continue")
        self.assertEqual(self.report([self.fail()]), "continue")
        self.assertEqual(self.report([self.fail()]), "stall:repeat")
        self.assertEqual(self.state()["stall"]["reason"], "repeat")

    def test_changed_set_resets_count(self):
        self.report([self.fail()])
        self.report([self.fail()])
        self.report([self.fail("other")])
        self.assertEqual(self.state()["repeat_count"], 1)

    def test_cap(self):
        outcomes = [self.report([self.fail(line=f"error {chr(97 + i)}")]) for i in range(10)]
        self.assertEqual(outcomes[-1], "stall:cap")
        self.assertEqual(outcomes[:-1], ["continue"] * 9)

    def test_repeat_wins_over_cap(self):
        self.run_verk("state", "answer-stall", "more")  # cap 15
        state = self.state()
        state["round_cap"] = 3
        (self.repo / ".verk/state.json").write_text(json.dumps(state))
        self.report([self.fail()])
        self.report([self.fail()])
        self.assertEqual(self.report([self.fail()]), "stall:repeat")

    def test_test_count_markers(self):
        self.report([], test_count=5)
        self.assertEqual(self.report([], test_count=3), "continue")
        self.assertEqual(self.state()["last_fingerprints"], ["tests-dropped"])
        self.report([], test_count=0)
        self.assertIn("no-tests", self.state()["last_fingerprints"])

    def test_null_count_keeps_previous(self):
        self.report([], test_count=5)
        self.assertEqual(self.report([], test_count=None), "pass")
        self.assertEqual(self.state()["test_count"], 5)

    def test_doc_modified(self):
        self.report([], doc_unchanged=False)
        self.assertEqual(self.state()["last_fingerprints"], ["design-doc-modified"])

    def test_hint_resets_and_more_raises_cap(self):
        self.report([self.fail()])
        self.report([self.fail()])
        self.run_verk("state", "answer-stall", "hint", "look at x")
        self.assertEqual(self.report([self.fail()]), "continue")
        self.run_verk("state", "answer-stall", "more")
        self.assertEqual(self.state()["round_cap"], 15)

    @staticmethod
    def miss(cid="lat"):
        return {"id": cid, "passed": False, "exit_code": 0, "metric_miss": True,
                "first_error_line": "median 9 misses target 8 (lower is better)"}

    def test_metric_miss_ends_in_target(self):
        self.assertEqual(self.report([self.miss()]), "continue")
        self.assertEqual(self.state()["last_fingerprints"], ["metric-miss:lat"])
        self.report([self.miss()])
        self.assertEqual(self.report([self.miss()]), "stall:target")
        self.assertEqual(self.state()["stall"]["reason"], "target")

    def test_metric_miss_with_failure_is_repeat(self):
        self.report([self.miss(), self.fail()])
        self.report([self.miss(), self.fail()])
        self.assertEqual(self.report([self.miss(), self.fail()]), "stall:repeat")

    def test_uncounted_checks_ignored(self):
        uncounted = dict(self.fail(), counted=False)
        self.assertEqual(self.report([uncounted]), "pass")

    def test_scope_and_harness_fingerprints(self):
        path = self.repo / ".verk" / "r.json"
        path.write_text(json.dumps({"round": 1, "doc_unchanged": True, "test_count": None,
                                    "out_of_scope": ["x.py"], "harness_modified": True,
                                    "checks": []}))
        self.out("stall", str(path))
        self.assertEqual(self.state()["last_fingerprints"], ["harness-modified", "out-of-scope"])

    def test_round_commit_updated(self):
        self.commit("main.py")
        self.report([self.fail()])
        sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=self.repo,
                             capture_output=True, text=True).stdout.strip()
        self.assertEqual(self.state()["round_commit"], sha)


if __name__ == "__main__":
    unittest.main()
