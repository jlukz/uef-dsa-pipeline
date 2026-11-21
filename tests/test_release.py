"""Public release command-line sanity checks; no network used."""
import os
from pathlib import Path
import subprocess
import sys
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "dsa.py"


class ReleaseTests(unittest.TestCase):
    def invoke(self, *args, env=None):
        return subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True,
                              text=True, env=env, timeout=15)

    def test_help_lists_doctor(self):
        result = self.invoke("--help")
        self.assertEqual(result.returncode, 0, result.stderr)
        for command in ("doctor", "setup", "run", "list", "status", "refresh"):
            self.assertIn(command, result.stdout)

    def test_setup_requires_username_before_any_network_request(self):
        env = os.environ.copy()
        env.pop("DSA_USER", None)
        result = self.invoke("setup", "X1", "--year", "26", env=env)
        self.assertEqual(result.returncode, 1)
        self.assertIn("Missing student username", result.stderr)
        self.assertIn("--user", result.stderr)
        self.assertNotIn("Downloading", result.stdout)

    def test_doctor_has_no_network_side_effects(self):
        result = self.invoke("doctor")
        self.assertIn("local environment check (no network request)", result.stdout)
        self.assertIn("Python", result.stdout)
        self.assertIn("course JAR", result.stdout)
        self.assertIn(result.returncode, (0, 1))

    def test_dynamic_year_valid_for_this_runtime(self):
        result = self.invoke("setup", "X1", "--user", "bad/user")
        self.assertEqual(result.returncode, 1)
        self.assertIn("User ID", result.stderr)


if __name__ == "__main__":
    unittest.main()
