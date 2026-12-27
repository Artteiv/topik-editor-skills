"""The environment of the local commands: what is missing, and the hand-over."""

import contextlib
import io
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).parent))
import local_env  # noqa: E402


class LocalEnvTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        patched = mock.patch.dict(os.environ, {"TOPIK_HOME": folder.name})
        patched.start()
        self.addCleanup(patched.stop)

    def build(self, script: str) -> None:
        """An environment whose Python is a shell script."""
        python = local_env.venv_python()
        python.parent.mkdir(parents=True)
        python.write_text(f"#!/bin/sh\n{script}\n")
        python.chmod(0o755)

    def ready_models(self) -> None:
        for name in local_env.MODELS:
            local_env.model_dir(name).mkdir(parents=True)
            (local_env.model_dir(name) / ".complete").write_text("x")

    def test_without_an_environment_a_command_stops_and_says_what_to_run(self):
        self.assertEqual(local_env.missing(), ["environment: not built yet"])
        with self.assertRaises(SystemExit) as stop:
            local_env.run_in_env(["topik.py", "cut"])
        self.assertIn("topik setup", str(stop.exception))

    @unittest.skipIf(os.name == "nt", "the fake Python is a shell script")
    def test_lists_each_missing_thing(self):
        self.build('case "$2" in *numpy*) echo "No module named numpy" >&2; exit 1;; esac')
        self.assertEqual(local_env.missing(), [
            "environment: built for another version of the skill",
            "package numpy: No module named numpy",
            "Whisper model turbo: not downloaded",
        ])

    @unittest.skipIf(os.name == "nt", "the fake Python is a shell script")
    def test_nothing_missing_then_the_command_runs_with_its_python(self):
        self.build("exit 0")
        self.ready_models()
        (self.home / "lock-id").write_text(local_env.lock_id())
        self.assertEqual(local_env.missing(), [])
        with mock.patch.object(os, "execv") as execv:
            local_env.run_in_env(["topik.py", "cut"])
        python = str(local_env.venv_python())
        execv.assert_called_once_with(python, [python, "topik.py", "cut"])

    def test_inside_the_environment_the_command_goes_on(self):
        with mock.patch.object(sys, "prefix", str(self.home / "venv")):
            self.assertIsNone(local_env.run_in_env(["topik.py", "cut"]))

    def test_setup_needs_uv(self):
        with mock.patch.object(local_env.shutil, "which", return_value=None), \
                contextlib.redirect_stderr(io.StringIO()), \
                self.assertRaises(SystemExit) as stop:
            local_env.setup()
        self.assertIn("uv not found", str(stop.exception))


if __name__ == "__main__":
    unittest.main()
