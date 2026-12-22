#!/usr/bin/env python3
"""bin/worktree-gc: ignored settings files, which `git worktree remove` deletes with the worktree.

Apart from tests/test_worktree_gc.py because bin/check runs files, not tests, side by side."""
from __future__ import annotations

import json
import pathlib
import shutil
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import test_worktree_gc  # noqa: E402
from test_worktree_gc import commit, run_gc  # noqa: E402

SECRET = "TOKEN=s3cret-value\n"
IGNORED = ".env*\n*.local\n*.key\n*.pem\n*.PEM\n*.log\nreal.txt\nnode_modules\n.venv\ndist\n"


class SettingsTests(test_worktree_gc.AnswerCase):
    def merged(self, name: str = "repo", path: pathlib.Path | None = None) -> tuple[pathlib.Path, pathlib.Path]:
        """A repository that ignores IGNORED, and its worktree with merged work."""
        repo = self.repo(name)
        (repo / ".git/info").mkdir(exist_ok=True)
        (repo / ".git/info/exclude").write_text(IGNORED)
        wt = self.worktree(repo, path=path)
        commit(wt, "work")
        self.land(repo)
        return repo, wt

    def test_ignored_settings_that_exist_only_here_are_unknown(self):
        """Each case: files here, files in the main checkout, and the paths the reason names, or None where nothing
        would be lost."""
        cases = {
            "identical": ({".env": SECRET}, {".env": SECRET}, None),
            "differing": ({".env": SECRET}, {".env": "TOKEN=other\n"}, ".env"),
            "same size": ({".env": "A=1\n"}, {".env": "A=2\n"}, ".env"),
            "in a subfolder, with a space": ({"apps/my web/.env.local": SECRET}, {".env.local": SECRET},
                                             "apps/my web/.env.local"),
            "a key and a certificate": ({"certs/dev.key": "k", "certs/Dev.PEM": "c"}, {}, "certs/Dev.PEM, certs/dev.key"),
            "local settings": ({"config.local": SECRET}, {}, "config.local"),
            "only what is made again": ({"node_modules/pkg/test.pem": "x", "node_modules/pkg/.env": "x",
                                         "sub/.venv/lib/cacert.pem": "x", "dist/.env": "x"}, {}, None),
            "another ignored file": ({"debug.log": "x"}, {}, None),
            "more than three": ({f"{name}.key": "k" for name in "abcde"}, {}, "a.key, b.key, c.key and 2 more"),
        }
        repo, wt = self.merged()
        for name, (here, main, reason) in cases.items():
            with self.subTest(name):
                written = [root / path for root, files in ((wt, here), (repo, main)) for path in files]
                for path, text in zip(written, [*here.values(), *main.values()]):
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_text(text)
                answer = json.loads(run_gc("--dry-run", "--json", str(wt)).stdout)[0]
                self.assertEqual(answer["status"], "unknown" if reason else "would_remove", answer)
                if reason:
                    self.assertIn(f"({reason})", answer["reasons"][0])
                for path in written:
                    path.unlink()

        (wt / ".env").write_text(SECRET)
        said = run_gc("--dry-run", str(wt)).stdout
        self.assertIn("(.env)", said)
        self.assertNotIn("s3cret", said, "contents are never printed")
        self.assertAnswer(wt, "unknown", "(.env)")
        shutil.copy(wt / ".env", repo / ".env")
        self.assertAnswer(wt, "remove")
        self.assertEqual(SECRET, (repo / ".env").read_text())

    def test_a_link_is_judged_by_what_it_points_to(self):
        repo, wt = self.merged()
        (self.tmp / "settings.env").write_text("A=1\n")
        (wt / "real.txt").write_text("A=1\n")
        for target, status in (("real.txt", "unknown"), ("missing", "would_remove"), ("../settings.env", "would_remove")):
            with self.subTest(target):
                (wt / ".env").unlink(missing_ok=True)
                (wt / ".env").symlink_to(target)
                self.assertEqual(json.loads(run_gc("--dry-run", "--json", str(wt)).stdout)[0]["status"], status)
        (wt / ".env").unlink()
        (wt / ".env").write_text("A=1\n")
        (repo / ".env").symlink_to(wt / ".env")
        self.assertAnswer(wt, "unknown", "(.env)")  # the main checkout only links to the file here

    def test_settings_in_an_unchanged_sibling_repository_make_the_bundle_unknown(self):
        bundle = self.tmp / "bundle"
        bundle.mkdir()
        self.merged("app", bundle / "app")
        lib = self.repo("lib")
        self.worktree(lib, path=bundle / "lib")
        (lib / ".git/info").mkdir(exist_ok=True)
        (lib / ".git/info/exclude").write_text(IGNORED)
        (bundle / "lib/.env").write_text("A=1\n")
        self.assertAnswer(bundle, "unknown", "lib: 1 ignored settings file(s)")


if __name__ == "__main__":
    unittest.main()
