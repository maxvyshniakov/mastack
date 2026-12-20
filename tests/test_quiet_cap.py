#!/usr/bin/env python3
"""Tests for bin/quiet-cap."""
from __future__ import annotations

import pathlib
import subprocess
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent


class QuietCapTests(unittest.TestCase):
    def test_enforces_max_chars_on_long_lines_non_utf8_and_missing_command(self):
        short = subprocess.run([sys.executable, str(ROOT / "bin/quiet-cap"), "--", sys.executable, "-c", "print('ok')"],
                               capture_output=True, text=True)
        self.assertEqual(short.returncode, 0)
        self.assertEqual(short.stdout, "ok\n")

        long_lines = "for i in range(200): print('x' * 5000 if i != 100 else 'ValueError: boom')\nimport sys; sys.exit(3)"
        capped = subprocess.run([sys.executable, str(ROOT / "bin/quiet-cap"), "--max-chars", "1000", "--",
                                 sys.executable, "-c", long_lines], capture_output=True, text=True)
        self.assertEqual(capped.returncode, 3)
        self.assertIn("capped at 1000 chars", capped.stdout)
        self.assertIn("ValueError: boom", capped.stdout)
        self.assertLessEqual(len(capped.stdout), 1200)

        non_utf8 = subprocess.run([sys.executable, str(ROOT / "bin/quiet-cap"), "--",
                                   sys.executable, "-c", "import sys; sys.stdout.buffer.write(b'\\xff\\xfeok\\n')"],
                                  capture_output=True, text=True)
        self.assertEqual(non_utf8.returncode, 0)

        missing = subprocess.run([sys.executable, str(ROOT / "bin/quiet-cap"), "--", "no-such-binary-mastack-test"],
                                 capture_output=True, text=True)
        self.assertEqual(missing.returncode, 127)
        self.assertNotIn("Traceback", missing.stderr)


if __name__ == "__main__":
    unittest.main()
