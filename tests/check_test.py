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
# Without a lease each scratch bin/check below would queue for the machine's real slots.
os.environ.setdefault("SLOTFATHER_LEASE", "held by the test")


class CheckTests(unittest.TestCase):
    def test_hook_git_context_cannot_change_the_pushed_repository(self):
        for with_index in (False, True):
            with self.subTest(with_index=with_index):
                self.check_hook_context(with_index)

    def run_check(self, tests: dict[str, str], *options: str, **environment: str):
        """bin/check of a scratch repository holding `tests`, with `environment` in its caller's."""
        temporary = tempfile.TemporaryDirectory(prefix="mastack-check-")
        self.addCleanup(temporary.cleanup)
        root, self.real_home = Path(temporary.name) / "repo", Path(temporary.name) / "real-home"
        for directory in (root / "bin", root / "tests", root / "hooks", self.real_home):
            directory.mkdir(parents=True)
        shutil.copyfile(ROOT / "bin/check", root / "bin/check")
        shutil.copyfile(ROOT / "hooks/hook_io.py", root / "hooks/hook_io.py")
        (root / "patterns").write_text("")
        for name, text in tests.items():
            (root / "tests" / name).write_text(text)
        env = {key: value for key, value in os.environ.items() if not key.startswith(("GIT_", "MASTACK_"))}
        env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL="/dev/null", HOME=str(self.real_home), **environment)
        for args in (("init", "-q"), ("add", ".")):
            subprocess.run(["git", "-C", str(root), *args], env=env, check=True)
        return subprocess.run([sys.executable, str(root / "bin/check"), "--patterns", str(root / "patterns"), *options],
                              cwd=root, env=env, capture_output=True, text=True, timeout=30)

    def test_a_test_that_writes_to_its_home_fails(self):
        """The runner gives each test an empty home, so one that forgets to isolate itself is caught there and other
        sessions writing to the real home are not."""
        log = "import sys; sys.path.insert(0, 'hooks'); import hook_io; "
        write = ("import pathlib; p = pathlib.Path.home() / {!r}; p.parent.mkdir(parents=True, exist_ok=True); "
                 "p.write_text('x')\n").format
        leaks = {"state_test.py": (log + "hook_io.log('guard.log', 'a leak')\n", ".local/state/mastack/guard.log")}
        for number, path in enumerate((".claude/settings.json", ".gemini/config/hooks.json", ".local/share/mastack/x")):
            leaks[f"write{number}_test.py"] = (write(path), path)
        leaks["link_test.py"] = ("import os, pathlib; h = pathlib.Path.home(); (h / '.agents').mkdir(); "
                                 "os.symlink('/nowhere', h / '.agents/skills')\n", ".agents/skills")
        leaks["folder_test.py"] = ("import pathlib; (pathlib.Path.home() / '.codex').mkdir()\n", ".codex")
        clean = {"isolated_test.py": "import os, tempfile\nwith tempfile.TemporaryDirectory() as own:\n"
                                     "    os.environ['MASTACK_HOOK_STATE'] = own\n    "
                                     + log + "hook_io.log('guard.log', 'kept to itself')\n",
                 "cache_test.py": write(".npm/_logs/x") + write("Library/Caches/python/x") + write(".cache/uv/x")}
        result = self.run_check({**{name: text for name, (text, _) in leaks.items()}, **clean})
        self.assertEqual(1, result.returncode, result.stdout + result.stderr)
        failed = ", ".join(f"tests/{name}" for name in sorted(leaks))
        self.assertIn(f"tests failed: {failed}\n", result.stderr, "only the ones that leak")
        for name, (_, path) in leaks.items():
            self.assertRegex(result.stdout, rf"tests/{name} wrote to its home directory: {path}\n")
        self.assertEqual([], list(self.real_home.iterdir()), "the real home is untouched")

    def test_no_setting_of_the_caller_reaches_a_test(self):
        names = ("MASTACK_FRICTION_STATE", "MASTACK_CLAUDE_SETTINGS", "MASTACK_PIN_DIR", "MASTACK_ADDED_LATER",
                 "XDG_DATA_HOME", "XDG_CACHE_HOME")
        result = self.run_check({"environment_test.py": "import os, sys\nsys.exit(' '.join(sorted(k for k in os.environ "
                                                        "if k.startswith(('MASTACK_', 'XDG_')))) or None)\n"},
                                **{name: "/caller" for name in names})
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)

    def test_the_tests_run_under_a_machine_slot_where_slotfather_is_installed(self):
        with tempfile.TemporaryDirectory() as directory:
            fake, calls = Path(directory) / "slotfather", Path(directory) / "calls"
            fake.write_text(f"""#!/bin/sh
echo "$@" >> '{calls}'
while [ "$1" != -- ]; do shift; done
shift
SLOTFATHER_LEASE=lease exec "$@"
""")
            fake.chmod(0o755)
            path = f"{directory}:{os.environ['PATH']}"
            probe = {"lease_test.py": "import os, sys\nsys.exit(any(k.startswith('SLOTFATHER_') for k in os.environ))\n"}
            result = self.run_check(probe, PATH=path, SLOTFATHER_LEASE="")
            self.assertEqual(0, result.returncode, result.stdout + result.stderr)
            self.assertIn("tests/lease_test.py passed", result.stderr)
            self.assertRegex(calls.read_text(), r"\Arun -n 2 --label mastack check -- .*--patterns .*\n\Z", "one lease")

            calls.unlink()
            self.assertEqual(0, self.run_check(probe, PATH=path, SLOTFATHER_LEASE="outer").returncode)
            self.assertFalse(calls.exists(), "a check already under a lease takes no second one")
            self.assertEqual(1, self.run_check({"a_test.py": "x = '10.1.2.3'\n"},  # check:allow (fixture leak)
                                               PATH=path, SLOTFATHER_LEASE="").returncode)
            self.assertFalse(calls.exists(), "a finding is reported without waiting for a slot")

    def test_no_more_test_files_run_at_once_than_the_lease_has_cores(self):
        for cores, together in (("1", False), ("2", True), ("0", True), ("", True), ("many", True)):
            with self.subTest(cores=cores), tempfile.TemporaryDirectory() as directory:
                # Each file waits to see the other one running: briefly when it must not, generously when it must.
                def probe(mine, other):
                    return (f"import pathlib, sys, time\nhere = pathlib.Path({directory!r})\n(here / {mine!r}).touch()\n"
                            f"end = time.monotonic() + {10 if together else 1}\n"
                            f"while not (met := (here / {other!r}).exists()) and time.monotonic() < end:\n"
                            "    time.sleep(0.01)\n"
                            + ("" if together else f"(here / {mine!r}).unlink()\n") + f"sys.exit(met is not {together})\n")
                result = self.run_check({"a_test.py": probe("a", "b"), "b_test.py": probe("b", "a")},
                                        SLOTFATHER_LEASE_CORES=cores)
                self.assertEqual(0, result.returncode, result.stdout + result.stderr)

    def test_a_hanging_test_is_stopped_with_its_children(self):
        with tempfile.TemporaryDirectory() as directory:
            pid = Path(directory) / "pid"
            result = self.run_check({"hangs_test.py": "import subprocess, sys, time\n"
                                     "child = subprocess.Popen(['sleep', '300'])\n"
                                     f"open({str(pid)!r}, 'w').write(str(child.pid))\n"
                                     "print('last words', flush=True)\ntime.sleep(300)\n"}, "--test-timeout", "2")
            self.assertEqual(1, result.returncode, result.stdout + result.stderr)
            self.assertIn("last words", result.stdout)
            self.assertIn("tests/hangs_test.py timed out after 2s", result.stdout)
            state = subprocess.run(["ps", "-o", "stat=", "-p", pid.read_text()], capture_output=True, text=True).stdout
            self.assertIn(state.strip()[:1], ("", "Z"), "the child is gone")

    def test_skipped_tests_are_listed_with_their_reason(self):
        result = self.run_check({"skips_test.py": """
import unittest
class T(unittest.TestCase):
    def test_a(self):
        "Its first line."
        self.skipTest("no tool here")
    @unittest.skip("not on this system")
    def test_b(self): pass
    def test_c(self): pass
unittest.main()
"""})
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        self.assertRegex(result.stderr, r"check: tests/skips_test.py skipped test_a.*no tool here")
        self.assertRegex(result.stderr, r"check: tests/skips_test.py skipped test_b.*not on this system")
        self.assertNotIn("test_c", result.stderr)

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
