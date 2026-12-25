#!/usr/bin/env python3
"""Tests for bin/ci, with `git` and `gh` replaced by stubs that answer from a file and log how they were called."""
from __future__ import annotations

import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
FULL = "0123456789abcdef0123456789abcdef01234567"
STUB = """#!{python}
import json, os, sys
tool = os.path.basename(sys.argv[0])
with open(os.environ["STUB_LOG"], "a") as log:
    log.write(json.dumps({{"tool": tool, "argv": sys.argv[1:], "cwd": os.getcwd()}}) + "\\n")
answers = json.load(open(os.environ["STUB_ANSWERS"]))
answer = answers.get("api" if sys.argv[1:2] == ["api"] else "runs" if tool == "gh" else "git", {{}})
sys.stdout.write(answer.get("out", ""))
sys.stderr.write(answer.get("err", ""))
sys.exit(answer.get("code", 0))
"""


def run(name="check", status="completed", conclusion="success"):
    return {"name": name, "workflowName": name, "status": status, "conclusion": conclusion,
            "url": f"https://github.com/acme/app/actions/runs/{name}"}


class CiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp(prefix="mastack-ci-")).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.bin = self.tmp / "bin"
        self.bin.mkdir()
        for tool in ("git", "gh"):
            (self.bin / tool).write_text(STUB.format(python=sys.executable))
            (self.bin / tool).chmod(0o755)
        self.checkout = self.tmp / "home" / "app"
        self.checkout.mkdir(parents=True)
        self.env = {"PATH": str(self.bin), "HOME": str(self.tmp / "home"), "STUB_LOG": str(self.tmp / "log"),
                    "STUB_ANSWERS": str(self.tmp / "answers.json")}

    def ci(self, *args, runs=None, api=None, git=None, cwd=None):
        """(exit status, stdout, stderr, the stub calls) of one `bin/ci` run."""
        answers = {"runs": runs if isinstance(runs, dict) else {"out": json.dumps(runs if runs is not None else [run()])},
                   "api": api or {"out": FULL + "\n"}, "git": git or {"out": FULL + "\n"}}
        (self.tmp / "answers.json").write_text(json.dumps(answers))
        (self.tmp / "log").write_text("")
        done = subprocess.run([sys.executable, str(ROOT / "bin" / "ci"), *args], capture_output=True, text=True,
                              env=self.env, cwd=cwd or self.tmp, timeout=30)
        calls = [json.loads(line) for line in (self.tmp / "log").read_text().splitlines()]
        return done.returncode, done.stdout, done.stderr, calls

    def test_a_short_sha_of_a_repository_is_made_full_by_github_before_the_runs_are_listed(self):
        code, out, err, calls = self.ci("acme/app", "0123456")
        self.assertEqual((0, ""), (code, err))
        self.assertEqual("success      check  https://github.com/acme/app/actions/runs/check\n", out)
        self.assertEqual([["api", "repos/acme/app/commits/0123456", "--jq", ".sha"],
                          ["run", "list", "--commit", FULL, "--limit", "100", "--json",
                           "name,workflowName,status,conclusion,url", "--repo", "acme/app"]],
                         [call["argv"] for call in calls])
        self.assertEqual(["gh", "gh"], [call["tool"] for call in calls])

    def test_a_full_sha_is_asked_of_nobody(self):
        code, _, _, calls = self.ci("acme/app", FULL.upper())
        self.assertEqual(0, code)
        self.assertEqual([["run", "list", "--commit", FULL]], [call["argv"][:4] for call in calls])

    def test_a_checkout_resolves_the_sha_with_its_own_git_and_lists_from_inside_it(self):
        for repo, cwd in ((str(self.checkout), None), ("~/app", None), ("app", None), ("app", self.tmp / "home")):
            with self.subTest(repo=repo, cwd=cwd):
                code, _, err, calls = self.ci(repo, "0123456", cwd=cwd)
                self.assertEqual((0, ""), (code, err))
                self.assertEqual(["git", "-C", str(self.checkout), "rev-parse", "--verify", "--quiet", "0123456^{commit}"],
                                 [calls[0]["tool"], *calls[0]["argv"]])
                self.assertEqual((str(self.checkout), ["run", "list", "--commit", FULL]),
                                 (calls[1]["cwd"], calls[1]["argv"][:4]))
                self.assertNotIn("--repo", calls[1]["argv"])

    def test_a_commit_the_checkout_does_not_have_is_resolved_by_github(self):
        code, _, _, calls = self.ci(str(self.checkout), "0123456", git={"code": 1})
        self.assertEqual(0, code)
        self.assertEqual((["api", "repos/{owner}/{repo}/commits/0123456", "--jq", ".sha"], str(self.checkout)),
                         (calls[1]["argv"], calls[1]["cwd"]))
        self.assertEqual(FULL, calls[2]["argv"][3])

    def test_a_checkout_under_the_scan_root_is_found_by_name(self):
        other = self.tmp / "repos" / "kit"
        other.mkdir(parents=True)
        self.env["MASTACK_SCAN_ROOT"] = str(self.tmp / "repos")
        code, _, _, calls = self.ci("kit", "0123456")
        self.assertEqual((0, str(other)), (code, calls[1]["cwd"]))

    def test_a_scan_root_written_with_a_tilde_is_expanded(self):
        (self.tmp / "home" / "repos" / "kit").mkdir(parents=True)
        self.env["MASTACK_SCAN_ROOT"] = "~/repos"
        code, _, err, calls = self.ci("kit", "0123456")
        self.assertEqual((0, str(self.tmp / "home" / "repos" / "kit")), (code, calls[1]["cwd"] if calls else err))

    def test_a_repo_that_names_nothing_is_refused_before_anything_runs(self):
        for repo in ("", "   ", "../missing", "./missing", "acme/..", "acme/.", "-acme/app", "acme/-app", "acme-/app",
                     "ac.me/app", "acme/app/extra", "acme/ap p"):
            with self.subTest(repo=repo):
                code, out, err, calls = self.ci("--", repo, "0123456", cwd=self.checkout)
                self.assertEqual((2, "", []), (code, out, calls), err)
                self.assertIn(f"{repo!r} is neither", err)
        for repo in ("acme/app", "a-c-m-e/.github", "Acme1/app_2.js"):
            with self.subTest(repo=repo):
                code, _, err, calls = self.ci(repo, "0123456")
                self.assertEqual((0, f"repos/{repo}/commits/0123456"), (code, calls[0]["argv"][1]), err)

    def test_no_runs_is_an_error_not_green(self):
        code, out, err, _ = self.ci("acme/app", "0123456", runs=[])
        self.assertEqual((3, ""), (code, out))
        self.assertIn(f"no runs for {FULL} in acme/app", err)

    def test_the_exit_status_tells_failed_from_pending_from_green(self):
        cases = [
            (0, [run(), run("docs", conclusion="skipped"), run("lint", conclusion="neutral")], ""),
            (1, [run(), run("e2e", conclusion="failure")], "1 of 2 runs failed"),
            (1, [run("e2e", conclusion="cancelled"), run("slow", "in_progress", "")], "1 of 2 runs failed"),
            (1, [run("e2e", conclusion="timed_out"), run("x", conclusion="startup_failure")], "2 of 2 runs failed"),
            (1, [run("odd", conclusion="")], "1 of 1 runs failed"),
            (4, [run(), run("slow", "in_progress", ""), run("later", "queued", "")], "2 of 3 runs still running"),
        ]
        for want, runs, says in cases:
            with self.subTest(runs=[(r["status"], r["conclusion"]) for r in runs]):
                code, out, err, _ = self.ci("acme/app", FULL, runs=runs)
                self.assertEqual(want, code, err)
                self.assertIn(says, err)
                self.assertEqual(len(runs), len(out.splitlines()), "every run is printed")
        _, out, _, _ = self.ci("acme/app", FULL, runs=[run("e2e", conclusion="failure"), run("slow", "in_progress", "")])
        self.assertEqual(["failure      e2e  https://github.com/acme/app/actions/runs/e2e",
                          "in_progress  slow  https://github.com/acme/app/actions/runs/slow"], out.splitlines())

    def test_what_cannot_be_read_exits_2_and_says_why(self):
        cases = [
            (("acme/app", "main"), {}, "main is not a commit SHA"),
            (("acme/app", "012"), {}, "012 is not a commit SHA"),
            (("no-such-checkout", FULL), {}, "'no-such-checkout' is neither"),
            (("acme/app", "0123456"), {"api": {"code": 1, "err": "gh: Not Found (HTTP 404)\nmore\n"}},
             "cannot resolve 0123456: gh: Not Found (HTTP 404)"),
            (("acme/app", "0123456"), {"api": {"out": '{"message": "x"}'}}, "cannot resolve 0123456: GitHub answered"),
            (("acme/app", FULL), {"runs": {"code": 4, "err": "gh: auth required"}},
             f"cannot list the runs of {FULL}: gh: auth required"),
            (("acme/app", FULL), {"runs": {"out": "not json"}}, "did not answer with a list of runs"),
            (("acme/app", FULL), {"runs": {"out": '{"message": "x"}'}}, "did not answer with a list of runs"),
        ]
        for args, answers, says in cases:
            with self.subTest(args=args, answers=answers):
                code, out, err, _ = self.ci(*args, **answers)
                self.assertEqual((2, ""), (code, out), err)
                self.assertIn(says, err)
                self.assertNotIn("Traceback", err)
        self.assertEqual(2, self.ci("acme/app")[0], "a missing argument")
        (self.bin / "gh").unlink()
        code, _, err, _ = self.ci("acme/app", FULL)
        self.assertEqual(2, code)
        self.assertIn("cannot run gh", err)

    def test_the_push_skill_points_at_it(self):
        skill = ROOT / "skills" / "push"
        self.assertIn("scripts/ci <repo> <sha>", (skill / "SKILL.md").read_text())
        self.assertEqual((ROOT / "bin" / "ci").resolve(), (skill / "scripts" / "ci").resolve())


if __name__ == "__main__":
    unittest.main()
