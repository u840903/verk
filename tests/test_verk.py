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

    def tearDown(self):
        self.tmp.cleanup()

    def write_registry(self, plugins):
        self.registry.write_text(json.dumps({"version": 2, "plugins": plugins}))

    def run_verk(self, *args, expect=0):
        env = dict(os.environ, VERK_PLUGINS_FILE=str(self.registry))
        proc = subprocess.run([sys.executable, str(SCRIPT), *args], cwd=self.repo,
                              capture_output=True, text=True, env=env)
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

    def init_state(self, slug="demo"):
        return self.run_verk("state", "init", "--slug", slug, "--base-branch", "main",
                             "--egm-root", "/egm", "--egm-version", "0.2.0")

    def state(self):
        return json.loads((self.repo / ".verk/state.json").read_text())

    def write_doc(self, checks, slug="demo"):
        doc = self.repo / "docs" / "designs" / f"{slug}.md"
        doc.parent.mkdir(parents=True, exist_ok=True)
        block = json.dumps({"checks": checks}, indent=2)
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


class CheckEmptyTest(RepoTest):
    def test_no_commits(self):
        self.assertEqual(self.out("check-empty"), "ok")

    def test_allowed_files(self):
        for f in ("README.md", "LICENSE", ".gitignore", ".github/workflows/x.yml"):
            self.commit(f)
        self.assertEqual(self.out("check-empty"), "ok")

    def test_nested_readme_not_allowed(self):
        self.commit("docs/README.md")
        self.assertIn("docs/README.md", self.out("check-empty", expect=1))

    def test_code_not_allowed(self):
        self.commit("main.py")
        self.assertIn("main.py", self.out("check-empty", expect=1))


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

    def test_doc_modified_after_freeze(self):
        doc = self.write_doc([{"id": "tests", "command": "true"}])
        sh(self.repo, "git", "add", ".")
        sh(self.repo, "git", "commit", "-q", "-m", "freeze")
        self.run_verk("state", "set-freeze")
        self.assertTrue(self.verify()["doc_unchanged"])
        doc.write_text(doc.read_text() + "\nedited\n")
        self.assertFalse(self.verify()["doc_unchanged"])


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

    def test_round_commit_updated(self):
        self.commit("main.py")
        self.report([self.fail()])
        sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=self.repo,
                             capture_output=True, text=True).stdout.strip()
        self.assertEqual(self.state()["round_commit"], sha)


if __name__ == "__main__":
    unittest.main()
