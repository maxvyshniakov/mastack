#!/usr/bin/env python3
"""Tests for bin/garden, with `git` and `gh` replaced by stubs that answer from a file and log how they were called."""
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
GARDEN = ROOT / "bin" / "garden"
REPO = "acme/app"
URL = f"https://github.com/{REPO}/issues/"
STUB = """#!{python}
import json, os, sys
tool = os.path.basename(sys.argv[0])
with open(os.environ["STUB_LOG"], "a") as log:
    log.write(json.dumps([tool, *sys.argv[1:]]) + "\\n")
answer = json.load(open(os.environ["STUB_ANSWERS"])).get(f"git {{sys.argv[1]}}" if tool == "git" else " ".join(sys.argv[1:3]), {{}})
sys.stdout.write(answer.get("out", ""))
sys.stderr.write(answer.get("err", ""))
sys.exit(answer.get("code", 0))
"""


def issue(number, body="", title="a defect", comments=(), labels=("garden",)):
    return {"number": number, "title": title, "body": body, "url": f"{URL}{number}",
            "comments": [{"body": text} for text in comments], "labels": [{"name": name} for name in labels]}


def item(loc, sev="P2", state="verified"):
    return f"[small] [{state}] [{sev}] {loc} — wrong · proof: `grep` finds 2 · cost: stale reads\n\nSeen at `abc1234`."


def option(call, name):
    """The value of `--name=value` in one logged call, None when the option is absent."""
    return next((part.split("=", 1)[1] for part in call if part.startswith(f"{name}=")), None)


class GardenTests(unittest.TestCase):
    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp(prefix="mastack-garden-")).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.bin = self.tmp / "bin"
        self.bin.mkdir()
        for tool in ("git", "gh"):
            (self.bin / tool).write_text(STUB.format(python=sys.executable))
            (self.bin / tool).chmod(0o755)
        self.env = {"PATH": str(self.bin), "HOME": str(self.tmp), "STUB_LOG": str(self.tmp / "log"),
                    "STUB_ANSWERS": str(self.tmp / "answers.json")}

    def garden(self, *args, issues=(), labels=("garden",), **answers):
        """(exit status, stdout, stderr, the stub calls) of one `bin/garden` run."""
        known = {"issue list": {"out": json.dumps(list(issues))},
                 "label list": {"out": json.dumps([{"name": name} for name in labels])},
                 "issue create": {"out": f"{URL}90\n"}, "issue comment": {"out": f"{URL}7#issuecomment-1\n"},
                 "git rev-parse": {"out": "abc1234\n"},
                 "git remote": {"out": f"origin\thttps://github.com/{REPO}.git (fetch)\n"}}
        known.update({name.replace("_", " "): answer for name, answer in answers.items()})
        (self.tmp / "answers.json").write_text(json.dumps(known))
        (self.tmp / "log").write_text("")
        done = subprocess.run([sys.executable, str(GARDEN), *args], capture_output=True, text=True, env=self.env,
                              cwd=self.tmp, timeout=30)
        self.assertNotIn("Traceback", done.stderr)
        calls = [json.loads(line) for line in (self.tmp / "log").read_text().splitlines()]
        return done.returncode, done.stdout, done.stderr, calls

    def add(self, *extra, answers=None, **fields):
        fields = {"repo": REPO, "size": "small", "state": "verified", "sev": "P2", "loc": "src/cache.py:12",
                  "title": "evict drops the newest entry", "proof": "pytest -k evict fails", "cost": "stale reads",
                  **fields}
        argv = [f"--{name}={value}" for name, value in fields.items() if value is not None]
        return self.garden("add", *argv, *extra, **(answers or {}))

    def writes(self, calls):
        return [call for call in calls if call[1:3] in (["issue", "create"], ["issue", "comment"], ["issue", "edit"],
                                                        ["label", "create"])]

    # add

    def test_add_files_the_item_with_the_label_and_the_sha_it_was_seen_at(self):
        code, out, err, calls = self.add()
        self.assertEqual(0, code, err)
        self.assertIn(f"{URL}90", out)
        (create,) = self.writes(calls)
        self.assertEqual(REPO, option(create, "--repo"))
        self.assertEqual("garden", option(create, "--label"))
        self.assertEqual("evict drops the newest entry", option(create, "--title"))
        self.assertEqual("[small] [verified] [P2] src/cache.py:12 — evict drops the newest entry"
                         " · proof: pytest -k evict fails · cost: stale reads\n\nSeen at `abc1234`.",
                         option(create, "--body"))
        self.assertIn(["git", "rev-parse", "--short", "HEAD"], calls)

    def test_add_takes_a_given_sha_without_asking_git(self):
        code, _, err, calls = self.add(sha="feed123")
        self.assertEqual(0, code, err)
        self.assertIn("Seen at `feed123`.", option(self.writes(calls)[0], "--body"))
        self.assertNotIn("git", [call[0] for call in calls])

    def test_items_below_the_floor_are_rejected_before_anything_runs(self):
        for fields in ({"sev": "P3"}, {"sev": "P3", "state": "unverified"}, {"sev": "P2", "state": "unverified"}):
            with self.subTest(fields):
                code, out, err, calls = self.add(**fields)
                self.assertEqual((1, "", []), (code, out, calls))
                self.assertIn("below garden floor: reject at triage", err)

    def test_an_unverified_p1_is_above_the_floor(self):
        code, _, err, calls = self.add(sev="P1", state="unverified")
        self.assertEqual(0, code, err)
        self.assertTrue(option(self.writes(calls)[0], "--body").startswith("[small] [unverified] [P1] "))

    def test_an_item_without_a_checkable_fact_is_refused_before_anything_runs(self):
        for fields, says in (({"loc": ""}, "--loc"), ({"loc": "src/cache.py"}, "--loc"), ({"loc": ":12"}, "--loc"),
                             ({"loc": "src/a.py:1,"}, "--loc"), ({"loc": "src/a.py:1:5"}, "--loc"),
                             ({"loc": "/srv/app/a.py:3"}, "--loc"),
                             ({"loc": "../other/a.py:3"}, "--loc"), ({"loc": "~/app/a.py:3"}, "--loc"),
                             ({"proof": "  "}, "--proof"), ({"cost": ""}, "--cost"), ({"title": " \n"}, "--title"),
                             ({"repo": ""}, "--repo"), ({"repo": "bad"}, "--repo"), ({"repo": "a/b/c"}, "--repo"),
                             ({"repo": "--help"}, "--repo"), ({"loc": ".:1"}, "--loc"), ({"loc": "a/..:1"}, "--loc"),
                             ({"loc": "a\\b.py:1"}, "--loc"), ({"loc": "src/a.py:0"}, "--loc"),
                             ({"loc": "src/a.py:9-2"}, "--loc"), ({"sha": ""}, "--sha"), ({"sha": "main"}, "--sha"),
                             ({"proof": None}, "--proof"), ({"sev": "P9"}, "--sev")):
            with self.subTest(fields):
                code, _, err, calls = self.add(**fields)
                self.assertEqual((2, []), (code, calls))
                self.assertIn(says, err.splitlines()[-1])

    def test_outside_a_git_repository_the_sha_must_be_given(self):
        code, _, err, calls = self.add(answers={"git remote": {"code": 128, "err": "fatal: not a git repository\n"}})
        self.assertEqual(2, code)
        self.assertIn("not a git repository", err)
        self.assertIn("--sha", err)
        self.assertEqual([], self.writes(calls))

    def test_the_sha_is_read_only_in_a_checkout_of_the_repository(self):
        remote = "{0}\t{1} (fetch)\n{0}\t{1} (push)\n"
        seen = ("seen", "7", "--repo", REPO, "--proof", "x")
        for url in ("git@github.com:acme/app.git", "https://github.com/Acme/App", "ssh://git@github.com/acme/app.git/"):
            with self.subTest(url):
                both = remote.format("origin", "git@github.com:me/fork.git") + remote.format("upstream", url)
                self.assertEqual(0, self.garden(*seen, **{"git remote": {"out": both}})[0])
        for listing in ("", remote.format("origin", "git@github.com:acme/app-two.git"),
                        remote.format("origin", "git@github.com:big-acme/app.git")):
            with self.subTest(listing):
                for code, _, err, calls in (self.garden(*seen, **{"git remote": {"out": listing}}),
                                            self.add(answers={"git remote": {"out": listing}})):
                    self.assertEqual((2, []), (code, self.writes(calls)))
                    self.assertIn("--sha", err)
        self.assertEqual(0, self.add(sha="feed123", answers={"git remote": {"out": ""}})[0])

    def test_a_value_that_looks_like_a_flag_stays_a_value(self):
        code, _, err, calls = self.add(title="--help")
        self.assertEqual(0, code, err)
        (create,) = self.writes(calls)
        self.assertEqual("--help", option(create, "--title"))
        self.assertNotIn("--help", create)

    def test_a_missing_label_is_created_before_the_issue(self):
        # `gh label list --search` also matches descriptions, and other labels may contain the word.
        code, _, err, calls = self.add(answers={"labels": ("garden-path",)})
        self.assertEqual(0, code, err)
        label, create = self.writes(calls)
        self.assertEqual(["gh", "label", "create", "garden"], label[:4])
        self.assertEqual(REPO, option(label, "--repo"))
        self.assertIn("--force", label, "another agent may have created it since")
        self.assertEqual(["issue", "create"], create[1:3])

    def test_dry_run_shows_the_issue_and_writes_nothing(self):
        code, out, err, calls = self.add("--dry-run", answers={"labels": ()})
        self.assertEqual(0, code, err)
        self.assertIn("[small] [verified] [P2] src/cache.py:12 — evict drops the newest entry", out)
        self.assertEqual([], self.writes(calls))

    def test_an_open_item_on_the_same_file_or_directory_stops_a_second_one(self):
        for where, body in (("same file", item("src/cache.py:90")),
                            ("a later site", item("lib/x.py:1, src/cache.py:4")),
                            ("the former item line", "W2 [small] [verified] `src/cache.py:4` — old · proof: x · cost: y"),
                            ("free text", "The cache in src/cache.py:4 drops entries")):
            with self.subTest(where):
                code, out, err, calls = self.add(answers={"issues": [issue(7, body, title="old defect")]})
                self.assertEqual(3, code)
                self.assertIn("old defect", out)
                self.assertIn(f"{URL}7", out)
                self.assertIn(f"garden seen 7 --repo {REPO} --proof", err)
                self.assertEqual([], self.writes(calls))

    def test_a_directory_counts_only_when_nested(self):
        for loc, other, expected in (("src/db/a.py:1", "src/db/b.py:3", 3), ("bin/garden:1", "bin/role:3", 0),
                                     ("README.md:1", "models.md:3", 0), ("README.md:1", "README.md:30", 3)):
            with self.subTest(loc=loc, other=other):
                self.assertEqual(expected, self.add(loc=loc, answers={"issues": [issue(7, item(other))]})[0])

    def test_every_site_of_the_new_item_is_compared(self):
        code, _, err, _ = self.add(loc="lib/a.py:1, src/cache.py:12",
                                   answers={"issues": [issue(7, item("src/cache.py:3"))]})
        self.assertEqual(3, code, err)

    def test_an_item_elsewhere_does_not_stop_a_new_one(self):
        # The proof names a file of the new item's directory, but the defect is elsewhere.
        elsewhere = "[small] [verified] [P2] lib/a.py:1 — wrong · proof: src/cache.py:3 reads it · cost: y"
        below = item("src/deep/cache.py:12")
        code, _, err, calls = self.add(answers={"issues": [issue(7, elsewhere), issue(8, below)]})
        self.assertEqual(0, code, err)
        self.assertEqual(1, len(self.writes(calls)))

    def test_force_new_files_beside_a_match(self):
        code, _, err, calls = self.add("--force-new", answers={"issues": [issue(7, item("src/cache.py:90"))]})
        self.assertEqual(0, code, err)
        self.assertEqual(1, len(self.writes(calls)))

    def test_nothing_is_filed_when_the_open_items_cannot_be_read(self):
        for answer in ({"code": 1, "err": "HTTP 401\n"}, {"out": "not json"}, {"out": "{}"}, {"out": "[null]"}):
            with self.subTest(answer):
                code, _, err, calls = self.add(answers={"issue_list": answer})
                self.assertEqual(2, code)
                self.assertTrue(err.startswith("garden: "), err)
                self.assertEqual([], self.writes(calls))

    # seen

    def test_seen_comments_the_proof_and_sha(self):
        code, _, err, calls = self.garden("seen", "7", "--repo", REPO, "--proof", "still fails\nat HEAD")
        self.assertEqual(0, code, err)
        (comment,) = self.writes(calls)
        self.assertEqual(["gh", "issue", "comment", "7"], comment[:4])
        self.assertEqual(REPO, option(comment, "--repo"))
        self.assertEqual("seen again (abc1234): still fails at HEAD", option(comment, "--body"))
        _, _, _, calls = self.garden("seen", "7", "--repo", REPO, "--proof", "x", "--sha", "feed123")
        self.assertEqual("seen again (feed123): x", option(self.writes(calls)[0], "--body"))

    def test_seen_needs_a_number_and_a_proof(self):
        for args in (("seven", "--proof", "x"), ("0", "--proof", "x"), ("7", "--proof", " "), ("7",)):
            with self.subTest(args):
                code, _, _, calls = self.garden("seen", *args, "--repo", REPO)
                self.assertEqual((2, []), (code, calls))

    # list

    ISSUES = [issue(1, item("src/a.py:1")), issue(2, "no location here"),
              issue(3, item("docs/b.md:1"), comments=["I agree", "seen again (abc1234): yes"]),
              issue(4, item("src/deep/c.ts:1", sev="P1", state="unverified")),
              issue(5, item("app/[id]/page.tsx:9")), issue(6, item("src/a.py:7, docs/z.md:2"))]

    def listed(self, *args, **kwargs):
        code, out, err, calls = self.garden("list", "--json", *args, issues=self.ISSUES, **kwargs)
        self.assertEqual(0, code, err)
        return [entry["number"] for entry in json.loads(out)], err, calls

    def test_list_puts_p1_first_then_repeats_then_verified_p2(self):
        numbers, _, calls = self.listed("--repo", REPO)
        self.assertEqual([4, 3, 1, 5, 6, 2], numbers)
        self.assertEqual((REPO, "garden", "open"), tuple(option(calls[0], f"--{o}") for o in ("repo", "label", "state")))

    def test_list_without_a_repo_lets_gh_use_the_checkout(self):
        self.assertNotIn("--repo", self.listed()[2][0])

    def test_list_keeps_only_items_on_the_given_paths(self):
        for globs, expected in (("src/*.py", [1, 6]), ("src/**", [4, 1, 6]), ("src", [4, 1, 6]), ("./src/", [4, 1, 6]),
                                ("**/*.ts", [4]), ("src/**/*.py", [1, 6]), ("docs/*.md,src/deep/**", [4, 3, 6]),
                                ("app/[id]/**", [5]), ("**/page.tsx", [5]), ("sr", []), ("src/?.py", [1, 6]),
                                ("src/*", [1, 6]), (".", [4, 3, 1, 5, 6]),
                                ("./", [4, 3, 1, 5, 6]), ("src/*/", [4]), ("*/", [4, 3, 1, 5, 6])):
            with self.subTest(globs):
                numbers, err, _ = self.listed("--paths", globs)
                self.assertEqual(expected, numbers)
                self.assertIn("issue 2", err, "an item without a location is named, not lost")

    def test_list_refuses_globs_that_would_match_nothing_unnoticed(self):
        for globs in ("", " , ", "src/{a,b}/**", "/abs/**", "~/app", "../other/**", "src/../lib", "src\\a.py"):
            with self.subTest(globs):
                code, _, err, calls = self.garden("list", "--paths", globs)
                self.assertEqual((2, []), (code, calls))
                self.assertIn("--paths", err)

    def test_null_fields_of_an_issue_read_as_empty(self):
        bare = {**issue(1), "body": None, "comments": None}
        silent = {**issue(2, item("src/a.py:1")), "comments": [{"body": None}, {"body": "seen again (abc1234): x"}]}
        code, out, err, _ = self.garden("list", "--json", issues=[bare, silent])
        self.assertEqual(0, code, err)
        self.assertEqual([(2, 1), (1, 0)], [(entry["number"], entry["seen_again"]) for entry in json.loads(out)])
        old = {**issue(4, title="(Garden) x"), "labels": None}
        code, out, err, _ = self.garden("migrate", issues=[old], **{"label list": {"out": '[{"name": null}]'}})
        self.assertEqual(0, code, err)
        self.assertIn("issue 4", out)

    def test_a_p0_ranks_with_p1(self):
        _, out, _, _ = self.garden("list", "--json", issues=[issue(1, item("a.py:1"), comments=["seen again: x"]),
                                                             issue(2, item("b.py:1", sev="P0"))])
        self.assertEqual([2, 1], [entry["number"] for entry in json.loads(out)])

    def test_list_prints_one_line_per_item(self):
        code, out, err, _ = self.garden("list", issues=self.ISSUES[2:4])
        self.assertEqual(0, code, err)
        first, second = out.splitlines()
        for text in ("4", "P1", "unverified", "src/deep/c.ts:1", "a defect", f"{URL}4"):
            self.assertIn(text, first)
        self.assertIn("seen again x1", second)

    def test_a_cut_off_list_is_an_error(self):
        code, _, err, _ = self.garden("list", issues=[issue(n) for n in range(1, 1001)])
        self.assertEqual(2, code)
        self.assertIn("1000", err)

    # migrate

    OLD = [issue(1, title="(Garden) stale cache", labels=()), issue(2, title="(garden) done", labels=("Garden", "bug")),
           issue(3, title="Garden path is wrong", labels=()), issue(4, title="Fix: (GARDEN) leak", labels=("bug",))]

    def test_migrate_labels_old_titled_issues_once(self):
        code, out, err, calls = self.garden("migrate", "--repo", REPO, issues=self.OLD, labels=())
        self.assertEqual(0, code, err)
        label, *edits = self.writes(calls)
        self.assertEqual(["label", "create", "garden"], label[1:4])
        self.assertEqual(["1", "4"], [edit[3] for edit in edits])
        for edit in edits:
            self.assertEqual(("garden", REPO), (option(edit, "--add-label"), option(edit, "--repo")))
        self.assertEqual("open", option(next(c for c in calls if c[1:3] == ["issue", "list"]), "--state"))

    def test_migrate_dry_run_and_nothing_to_do_write_nothing(self):
        code, out, err, calls = self.garden("migrate", "--dry-run", issues=self.OLD, labels=())
        self.assertEqual((0, []), (code, self.writes(calls)), err)
        self.assertIn("stale cache", out)
        code, _, err, calls = self.garden("migrate", issues=self.OLD[1:3], labels=())
        self.assertEqual((0, []), (code, self.writes(calls)), err)

    # wiring

    def test_a_missing_gh_is_reported(self):
        (self.bin / "gh").unlink()
        code, _, err, _ = self.garden("list")
        self.assertEqual(2, code)
        self.assertIn("cannot run gh", err)

    def test_the_orchestrate_skill_carries_it(self):
        link = ROOT / "skills" / "orchestrate" / "scripts" / "garden"
        self.assertEqual(GARDEN.resolve(), link.resolve())
        self.assertTrue(os.access(link, os.X_OK))


if __name__ == "__main__":
    unittest.main()
