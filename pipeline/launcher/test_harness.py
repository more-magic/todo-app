"""Tests for the black-box harness."""

import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from harness import run_harness


class HarnessTests(unittest.TestCase):
    """Exercise invocation outcomes and environment isolation."""

    def test_success_and_workspace(self):
        """Run in the specified workspace."""
        with tempfile.TemporaryDirectory() as directory:
            workspace = Path(directory)
            command = [sys.executable, "-c", "from pathlib import Path; Path('result').touch()"]
            self.assertEqual(run_harness(command, workspace, 5), "success")
            self.assertTrue((workspace / "result").exists())

    def test_failure_and_missing_command(self):
        """Report unsuccessful exits and launch failures."""
        with tempfile.TemporaryDirectory() as directory:
            workspace = Path(directory)
            self.assertEqual(run_harness([sys.executable, "-c", "raise SystemExit(2)"], workspace, 5), "error")
            self.assertEqual(run_harness(["/nonexistent/harness-command"], workspace, 5), "error")

    def test_timeout(self):
        """Report a timed-out command."""
        with tempfile.TemporaryDirectory() as directory:
            command = [sys.executable, "-c", "import time; time.sleep(20)"]
            self.assertEqual(run_harness(command, Path(directory), 1), "timeout")

    def test_credentials_and_input(self):
        """Hide credentials and provide end-of-file on standard input."""
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {"GITHUB_TOKEN": "secret", "GH_TOKEN": "secret"}):
            command = [sys.executable, "-c", "import os, sys; assert 'GITHUB_TOKEN' not in os.environ; assert 'GH_TOKEN' not in os.environ; assert sys.stdin.read() == ''"]
            self.assertEqual(run_harness(command, Path(directory), 5), "success")


if __name__ == "__main__":
    unittest.main()
