import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

MODULE = Path(__file__).resolve().parents[1] / "dsa.py"
spec = importlib.util.spec_from_file_location("dsa", MODULE)
dsa = importlib.util.module_from_spec(spec)
import sys
sys.modules[spec.name] = dsa
spec.loader.exec_module(dsa)

PREFIX = "TRAI_26_X9"
FILES = {
    PREFIX + ".java": "public interface TRAI_26_X9 { int f(); }",
    PREFIX + "_skeleton.java": "public class TRAI_26_X9_skeleton implements TRAI_26_X9 { public int f(){ return 0; } }",
    PREFIX + "_test.java": '''public class TRAI_26_X9_test {
        static TRAI_26_X9 mySolution = new TRAI_26_X9_simo();
        public static void main(String[] args) {
            System.out.println("Out of 3 extra tests, 2 were correct.");
            System.out.println("Some tests had errors.");
        }
    }'''
}


class PipelineTests(unittest.TestCase):
    def test_personalizes_non_skeleton_reference(self):
        result = dsa.personalize(PREFIX, "studentid", FILES)
        self.assertIn("TRAI_26_X9_studentid", result[PREFIX + "_test.java"])
        self.assertNotIn("_simo", result[PREFIX + "_test.java"])
        self.assertIn("public class TRAI_26_X9_studentid", result[PREFIX + "_studentid.java"])

    def test_setup_split_preserves_originals_and_never_overwrites(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(dsa, "fetch_file", side_effect=lambda name, base: FILES[name]):
            root = Path(temp)
            output = dsa.setup("X9", "studentid", "26", root)
            sol = output / "submission" / (PREFIX + "_studentid.java")
            self.assertTrue(sol.is_file())
            self.assertTrue((output / "exercises" / (PREFIX + "_test.java")).is_file())
            self.assertTrue((output / "exercises" / "originals" / (PREFIX + "_skeleton.java.txt")).is_file())
            self.assertEqual(json.loads((output / "dsa-manifest.json").read_text())["schema_version"], 2)
            sol.write_text("student's precious edits", encoding="utf-8")
            with self.assertRaises(dsa.PipelineError):
                dsa.setup("X9", "studentid", "26", root)
            self.assertEqual(sol.read_text(encoding="utf-8"), "student's precious edits")

    def test_failed_download_creates_no_workspace(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(dsa, "fetch_file", side_effect=dsa.PipelineError("not published")):
            root = Path(temp)
            with self.assertRaises(dsa.PipelineError):
                dsa.setup("X9", "studentid", "26", root)
            self.assertFalse((root / "dsa1").exists())

    def test_validations(self):
        for assignment, user, year in [("X0", "studentid", "26"), ("X5", "../oops", "26"), ("X5", "studentid", "2026")]:
            with self.assertRaises(dsa.PipelineError):
                dsa.validate_inputs(assignment, user, year)

    def test_result_parser(self):
        result = dsa.parse_test_output("Out of 52 extra tests, 21 were correct.\nSome tests had errors.")
        self.assertEqual((result.status, result.correct, result.total), ("FAIL", 21, 52))
        self.assertEqual(dsa.parse_test_output("Out of 3 extra tests, 3 were correct.").status, "PASS")
        self.assertEqual(dsa.parse_test_output("All done but no counts").status, "UNKNOWN")
        self.assertEqual(dsa.parse_test_output("Wrong result: false, expected: true").status, "FAIL")

    def test_x5_boolean_results(self):
        # Real X5-style tests report each result as "Test ok: true/false" and
        # may end with "Some errors", even though Java exits with code 0.
        output = (
            "Testing setsetsize ~0\nTest ok: true\n"
            + "Testing setsetsize ~1\nTest ok: false\n" * 12
            + "Testing setsetsize ~0\nTest ok: true\n"
            + " Some errors\n"
        )
        report = dsa.parse_test_output(output)
        self.assertEqual((report.status, report.correct, report.total), ("FAIL", 2, 14))
        report = dsa.parse_test_output("Test ok: true\nTest ok: true\n")
        self.assertEqual((report.status, report.correct, report.total), ("PASS", 2, 2))
        report = dsa.parse_test_output("Some errors\n")
        self.assertEqual((report.status, report.correct, report.total), ("FAIL", None, None))
        report = dsa.parse_test_output("Ascending order ok\nUnique elements ok\n")
        self.assertEqual(report.status, "UNKNOWN")

    def test_x4_random_test_summary(self):
        # X4 has initial/fixed tests AND a separate random-test summary.
        output = ("Test, n = 1 expected result=true\nNot correct result\n"
                  "Test, n = 2 expected result=false\nCorrect result\n"
                  "Some problems in initial tests\n"
                  "Out of 57 random tests, 26 were correct.\n"
                  "Some tests had errors.\n")
        report = dsa.parse_test_output(output)
        self.assertEqual((report.status, report.correct, report.total, report.suite),
                         ("FAIL", 26, 57, "random"))
        report = dsa.parse_test_output("Out of 6 random tests, 6 were correct.\n")
        self.assertEqual((report.status, report.correct, report.total, report.suite),
                         ("PASS", 6, 6, "random"))
        report = dsa.parse_test_output("Out of 6 random tests, 6 were correct.\nSome tests had errors.\n")
        self.assertEqual(report.status, "FAIL")
        self.assertEqual(dsa.parse_test_output("Out of 52 extra tests, 21 were correct.").suite, "extra")

    def test_list_directory_parser(self):
        parser = dsa._DirectoryLinks()
        parser.feed('''<a href="TRAI_26_X5.java">X5</a><a href="TRAI_26_t14_15_skeleton.java">t14</a>
                       <a href="../other.java">no</a>''')
        self.assertIn("TRAI_26_X5.java", parser.files)
        self.assertIn("TRAI_26_t14_15_skeleton.java", parser.files)
        self.assertNotIn("../other.java", parser.files)

    @unittest.skipUnless(shutil.which("javac") and shutil.which("java"), "JDK not available")
    def test_end_to_end_java_and_v01_backwards_compat(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(dsa, "fetch_file", side_effect=lambda name, base: FILES[name]):
            root = Path(temp)
            output = dsa.setup("X9", "studentid", "26", root)
            self.assertEqual(dsa.run("X9", "26", root), 2)  # java code exits 0 but tests incomplete
            # Also test legacy flat workspaces in place
            processed = dsa.personalize(PREFIX, "studentid", FILES)
            legacy = root / "dsa1" / "2026" / "X8"
            legacy.mkdir()
            prefix8 = "TRAI_26_X8"
            for name, content in processed.items():
                (legacy / name.replace(PREFIX, prefix8)).write_text(content.replace(PREFIX, prefix8), encoding="utf-8")
            (legacy / "dsa-manifest.json").write_text(json.dumps({"year": "2026", "assignment": "X8", "user_id": "studentid", "test_class": prefix8 + "_test"}), encoding="utf-8")
            self.assertEqual(dsa.run("X8", "26", root), 2)


if __name__ == "__main__":
    unittest.main()
