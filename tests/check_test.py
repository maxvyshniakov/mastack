#!/usr/bin/env python3
"""The pre-push test runner isolates fixture Git commands from the pushed repository."""
from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent.parent


class CheckTests(unittest.TestCase):
    def test_hook_git_context_cannot_change_the_pushed_repository(self):
        for with_index in (False, True):
            with self.subTest(with_index=with_index):
                self.check_hook_context(with_index)

    def test_each_test_has_its_own_home_and_fails_when_it_writes_to_the_default_state(self):
        """The runner gives each test an empty home, so one that forgets to isolate its state is caught there and
        other sessions writing to the real state directory are not."""
        with tempfile.TemporaryDirectory(prefix="mastack-check-") as temporary:
            root = Path(temporary) / "repo"
            for directory in ("bin", "tests", "hooks"):
                (root / directory).mkdir(parents=True)
            shutil.copyfile(ROOT / "bin/check", root / "bin/check")
            shutil.copyfile(ROOT / "hooks/hook_io.py", root / "hooks/hook_io.py")
            (root / "patterns").write_text("")
            log = "import sys; sys.path.insert(0, 'hooks'); import hook_io; "
            (root / "tests/leaks_test.py").write_text(log + "hook_io.log('guard.log', 'a leak')\n")
            (root / "tests/isolated_test.py").write_text(
                "import os, tempfile\nos.environ['MASTACK_HOOK_STATE'] = tempfile.mkdtemp()\n"
                + log + "hook_io.log('guard.log', 'kept to itself')\n")
            real = Path(temporary) / "real-home"
            real.mkdir()
            env = {key: value for key, value in os.environ.items() if not key.startswith(("GIT_", "MASTACK_"))}
            env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL="/dev/null", HOME=str(real),
                       XDG_STATE_HOME=str(real / "xdg-state"))
            for args in (("init", "-q"), ("add", ".")):
                subprocess.run(["git", "-C", str(root), *args], env=env, check=True)
            result = subprocess.run([sys.executable, str(root / "bin/check"), "--patterns", str(root / "patterns")],
                                    cwd=root, env=env, capture_output=True, text=True, timeout=30)
            self.assertEqual(1, result.returncode, result.stdout + result.stderr)
            self.assertIn("tests failed: tests/leaks_test.py\n", result.stderr, "only the one that leaks")
            self.assertIn(".local/state/mastack/guard.log", result.stdout)
            self.assertEqual([], list(real.iterdir()), "the real home is untouched")

    def check_hook_context(self, with_index):
        with tempfile.TemporaryDirectory(prefix="mastack-check-") as temporary:
            root = Path(temporary)
            (root / "bin").mkdir()
            (root / "tests").mkdir()
            shutil.copyfile(ROOT / "bin/check", root / "bin/check")
            patterns = root / "patterns"
            patterns.write_text("")
            (root / "tests/probe_test.py").write_text('''
from pathlib import Path
import subprocess
import tempfile
with tempfile.TemporaryDirectory() as temporary:
    child = Path(temporary) / "child"
    subprocess.run(["git", "init", "-q", str(child)], check=True)
    subprocess.run(["git", "-C", str(child), "-c", "user.name=Fixture",
                    "-c", "user.email=fixture@example.com", "commit", "-q",
                    "--allow-empty", "-m", "fixture"], check=True)
    subprocess.run(["git", "init", "-q", "--bare", str(Path(temporary) / "bare")], check=True)
''')
            env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
            env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL="/dev/null")

            def git(*args):
                return subprocess.check_output(["git", "-C", str(root), *args], env=env, text=True).strip()

            git("init", "-q", "-b", "fixture")
            git("add", ".")
            git("-c", "user.name=Fixture", "-c", "user.email=fixture@example.com", "commit", "-qm", "base")
            original = git("rev-parse", "HEAD")
            context = {**env, "GIT_DIR": str(root / ".git")}
            if with_index:
                context["GIT_INDEX_FILE"] = str(root / ".git/index")
            result = subprocess.run([sys.executable, str(root / "bin/check"), "--patterns", str(patterns)],
                                    cwd=root, env=context, capture_output=True, text=True, timeout=30)
            self.assertEqual(0, result.returncode, result.stdout + result.stderr)
            bare = subprocess.check_output(["git", "--git-dir", str(root / ".git"), "config", "--get", "core.bare"],
                                           env=env, text=True).strip()
            head = subprocess.check_output(["git", "--git-dir", str(root / ".git"), "rev-parse", "HEAD"],
                                           env=env, text=True).strip()
            self.assertEqual(("false", original), (bare, head), "fixture Git mutated the pushed repository")

    def test_parallel_runner_reports_failing_file_among_passing_files(self):
        with tempfile.TemporaryDirectory(prefix="mastack-check-fail-") as temporary:
            root = Path(temporary)
            (root / "bin").mkdir()
            (root / "tests").mkdir()
            shutil.copyfile(ROOT / "bin/check", root / "bin/check")
            patterns = root / "patterns"
            patterns.write_text("")
            (root / "tests/a_fail_test.py").write_text("import sys\nprint('boom-from-a')\nsys.exit(1)\n")
            (root / "tests/b_pass_test.py").write_text("import sys\nsys.exit(0)\n")
            env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
            env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL="/dev/null")
            subprocess.run(["git", "-C", str(root), "init", "-q", "-b", "main"], env=env, check=True)
            subprocess.run(["git", "-C", str(root), "add", "."], env=env, check=True)
            subprocess.run(["git", "-C", str(root), "-c", "user.name=F", "-c", "user.email=f@example.com",
                            "commit", "-qm", "base"], env=env, check=True)
            result = subprocess.run([sys.executable, str(root / "bin/check"), "--patterns", str(patterns)],
                                    cwd=root, env=env, capture_output=True, text=True, timeout=30)
            self.assertEqual(1, result.returncode, result.stdout + result.stderr)
            self.assertIn("boom-from-a", result.stdout)
            self.assertIn("check: tests/b_pass_test.py passed", result.stderr)
            self.assertIn("check: tests failed: tests/a_fail_test.py", result.stderr)


class CommitMessageTests(unittest.TestCase):
    """Commit messages: a line closing this repository's own issue passes; other issue refs and outgoing
    commits' findings fail, in --history and before a push."""

    def repo(self, temporary, messages, pushed=0):
        root = Path(temporary)
        (root / "bin").mkdir()
        shutil.copyfile(ROOT / "bin/check", root / "bin/check")
        env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
        env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL="/dev/null")
        self.env = env

        def git(*args):
            return subprocess.check_output(["git", "-C", str(root), *args], env=env, text=True).strip()

        git("init", "-q", "-b", "main")
        git("add", ".")
        git("-c", "user.name=F", "-c", "user.email=f@example.com", "commit", "-qm", "base")
        for n, message in enumerate(messages):
            if n == pushed:
                git("update-ref", "refs/remotes/origin/main", "HEAD")
            git("-c", "user.name=F", "-c", "user.email=f@example.com", "commit", "-q", "--allow-empty", "-m", message)
        if pushed >= len(messages):
            git("update-ref", "refs/remotes/origin/main", "HEAD")
        return root

    def check(self, root, *args):
        patterns = root / "patterns"
        patterns.write_text("")
        return subprocess.run([sys.executable, str(root / "bin/check"), "--patterns", str(patterns), *args],
                              cwd=root, env=self.env, capture_output=True, text=True, timeout=30)

    def test_history(self):
        cases = [("feat: x\n\nCloses #10", 0), ("fix: y\n\nFixes #3\nRefs #4", 0),  # check:allow (fixture issue refs)
                 ("fix(hooks): green gate (Fixes #38)", 0),  # check:allow (fixture issue ref)
                 ("fix(hooks): colon form (Fixes: #38)", 0),  # check:allow (fixture issue ref)
                 ("feat: x\n\nsee #10 for why", 1), ("feat: x\n\nCloses other/repo#10", 1),  # check:allow (fixture issue refs)
                 ("fix: leak (Fixes #38) /Users/someone/secret", 1),  # check:allow (fixture leak)
                 ("fix: leak (Fixes #38) ghp_0123456789abcdefghij", 1),  # check:allow (fixture leak)
                 ("fix: leak (Fixes #38) other/repo#9", 1),  # check:allow (fixture leak)
                 ("fix: leak (Fixes #38) see #9", 1)]  # check:allow (fixture leak)
        for message, code in cases:
            with self.subTest(message=message), tempfile.TemporaryDirectory(prefix="mastack-msg-") as temporary:
                result = self.check(self.repo(temporary, [message], pushed=1), "--history")
                self.assertEqual(code, result.returncode, result.stdout + result.stderr)

    def test_outgoing_messages_before_push(self):
        with tempfile.TemporaryDirectory(prefix="mastack-msg-") as temporary:
            root = self.repo(temporary, ["see #7 here"], pushed=0)  # check:allow (fixture issue refs)
            result = self.check(root)
            self.assertEqual(1, result.returncode, result.stdout + result.stderr)
            self.assertIn("issue ref: #7", result.stdout)  # check:allow (fixture issue refs)

    def test_pushed_messages_are_not_rescanned_before_push(self):
        with tempfile.TemporaryDirectory(prefix="mastack-msg-") as temporary:
            root = self.repo(temporary, ["see #7 here"], pushed=1)  # check:allow (fixture issue refs)
            self.assertEqual(0, self.check(root).returncode)


if __name__ == "__main__":
    unittest.main()
