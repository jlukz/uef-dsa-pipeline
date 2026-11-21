"""Offline tests for v0.4 publication-aware status and non-destructive refresh."""
import contextlib
from io import StringIO
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

MODULE = Path(__file__).resolve().parents[1] / "dsa.py"
spec = importlib.util.spec_from_file_location("dsa_weekly_tests", MODULE)
dsa = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = dsa
spec.loader.exec_module(dsa)

X = "TRAI_26_X2"
T = "TRAI_26_t14_15"
X_SRC = {
    X + ".java": "public interface TRAI_26_X2 {}",
    X + "_skeleton.java": "public class TRAI_26_X2_skeleton implements TRAI_26_X2 {}",
    X + "_test.java": "public class TRAI_26_X2_test { static TRAI_26_X2 mySolution = new TRAI_26_X2_skeleton(); }",
}
T_SRC = {T + "_skeleton.java": "public class TRAI_26_t14_15_skeleton { public static void main(String[] args){} }"}
EXAMPLE = T + "_example.java"
TEST = T + "_test.java"
PDF = "dsaI_26_de4.pdf"


class WeeklyTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        with patch.object(dsa, "published_files", return_value=set(T_SRC)), \
             patch.object(dsa, "fetch_file", side_effect=lambda filename, source: T_SRC[filename]):
            self.folder = dsa.setup("t14_15", "studentid", "26", self.root)
        self.student = self.folder / "submission" / (T + "_studentid.java")
        self.student.write_text("// MY UNREPLACED WORK", encoding="utf-8")

    def tearDown(self):
        self.temp.cleanup()

    def test_status_newly_published_reference_and_local_only(self):
        with patch.object(dsa, "published_files", return_value={T + "_skeleton.java", EXAMPLE,
                                                                  X + ".java", X + "_test.java"}):
            output = StringIO()
            with contextlib.redirect_stdout(output):
                dsa.status("26", self.root)
            self.assertIn("t14_15", output.getvalue())
            self.assertIn("new reference(s) available", output.getvalue())
            self.assertIn("X2", output.getvalue())
            self.assertIn("partial", output.getvalue())
        with patch.object(dsa, "published_files", return_value=set()):
            output = StringIO()
            with contextlib.redirect_stdout(output):
                dsa.status("26", self.root)
            self.assertIn("not currently listed; prepared", output.getvalue())

    def test_status_offline_no_network(self):
        with patch.object(dsa, "published_files", side_effect=AssertionError("network forbidden")):
            out = StringIO()
            with contextlib.redirect_stdout(out):
                dsa.status("26", self.root, offline=True)
        self.assertIn("offline", out.getvalue().lower())
        self.assertIn("t14_15", out.getvalue())

    def test_refresh_adds_late_example_and_test_never_overwrites_student(self):
        data = {EXAMPLE: "public class TRAI_26_t14_15_example {}",
                TEST: "public class TRAI_26_t14_15_test {}"}
        with patch.object(dsa, "published_files", return_value=set(T_SRC) | set(data)), \
             patch.object(dsa, "fetch_file", side_effect=lambda filename, source: data[filename]):
            self.assertEqual(dsa.refresh("t14_15", "26", self.root), 2)
        self.assertEqual(self.student.read_text(encoding="utf-8"), "// MY UNREPLACED WORK")
        exercises = self.folder / "exercises"
        self.assertEqual((exercises / EXAMPLE).read_text(encoding="utf-8"), data[EXAMPLE])
        self.assertEqual((exercises / TEST).read_text(encoding="utf-8"), data[TEST])
        manifest = json.loads((self.folder / "dsa-manifest.json").read_text(encoding="utf-8"))
        self.assertIn("exercises/" + TEST, manifest["files"]["references"])
        # If instructor later changes content, refresh does NOT touch existing files.
        with patch.object(dsa, "published_files", return_value=set(T_SRC) | set(data)), \
             patch.object(dsa, "fetch_file", side_effect=AssertionError("no refetch")):
            self.assertEqual(dsa.refresh("t14_15", "26", self.root), 0)
        self.assertEqual((exercises / EXAMPLE).read_text(encoding="utf-8"), data[EXAMPLE])
        self.assertEqual(self.student.read_text(encoding="utf-8"), "// MY UNREPLACED WORK")

    def test_refresh_dry_run_does_not_download_or_change_manifest(self):
        manifest_file = self.folder / "dsa-manifest.json"
        before = manifest_file.read_bytes()
        with patch.object(dsa, "published_files", return_value=set(T_SRC) | {EXAMPLE}), \
             patch.object(dsa, "fetch_file", side_effect=AssertionError("dry-run downloaded")):
            self.assertEqual(dsa.refresh("t14_15", "26", self.root, dry_run=True), 0)
        self.assertEqual(before, manifest_file.read_bytes())
        self.assertFalse((self.folder / "exercises" / EXAMPLE).exists())

    def test_unpublished_new_reference_is_not_created(self):
        with patch.object(dsa, "published_files", return_value=set(T_SRC)), \
             patch.object(dsa, "fetch_file", side_effect=AssertionError("nothing new")):
            self.assertEqual(dsa.refresh("t14_15", "26", self.root), 0)
        self.assertEqual(self.student.read_text(encoding="utf-8"), "// MY UNREPLACED WORK")

    def test_x_refresh_only_downloads_example_not_original_test(self):
        with patch.object(dsa, "published_files", return_value=set(X_SRC)), \
             patch.object(dsa, "fetch_file", side_effect=lambda filename, source: X_SRC[filename]):
            xfolder = dsa.setup("X2", "studentid", "26", self.root)
        existing_test = xfolder / "exercises" / (X + "_test.java")
        before = existing_test.read_bytes()
        xexample = X + "_example.java"
        with patch.object(dsa, "published_files", return_value=set(X_SRC) | {xexample}), \
             patch.object(dsa, "fetch_file", side_effect=lambda filename, source: "public class TRAI_26_X2_example {}"):
            self.assertEqual(dsa.refresh("X2", "26", self.root), 1)
        self.assertEqual(before, existing_test.read_bytes())
        self.assertTrue((xfolder / "exercises" / xexample).is_file())

    def test_pdf_optional_downloaded_on_request_and_never_replaced(self):
        fake_pdf = b"%PDF-1.4\nCourse PDF contents"
        with patch.object(dsa, "published_files", return_value=set(T_SRC)), \
             patch.object(dsa, "_read_url", return_value=fake_pdf):
            self.assertEqual(dsa.refresh("t14_15", "26", self.root, week=4), 1)
        path = self.folder / "exercises" / PDF
        self.assertEqual(path.read_bytes(), fake_pdf)
        with patch.object(dsa, "published_files", return_value=set(T_SRC)), \
             patch.object(dsa, "_read_url", side_effect=AssertionError("not redownloaded")):
            self.assertEqual(dsa.refresh("t14_15", "26", self.root, week=4), 0)
        self.assertEqual(path.read_bytes(), fake_pdf)

    def test_pdf_missing_nonfatal(self):
        with patch.object(dsa, "published_files", return_value=set(T_SRC)), \
             patch.object(dsa, "_read_url", side_effect=dsa.PipelineError("HTTP 404")):
            self.assertEqual(dsa.refresh("t14_15", "26", self.root, week=4), 0)
        self.assertFalse((self.folder / "exercises" / PDF).exists())

    def test_missing_workspace_rejected_without_changes(self):
        with self.assertRaisesRegex(dsa.PipelineError, "No prepared workspace"):
            dsa.refresh("X5", "26", self.root)
        self.assertFalse(dsa.assignment_directory(self.root, "26", "X5").exists())

    def test_invalid_manifest_does_not_touch_student_files(self):
        mf = self.folder / "dsa-manifest.json"
        record = json.loads(mf.read_text(encoding="utf-8"))
        record["assignment"] = "t99"
        mf.write_text(json.dumps(record), encoding="utf-8")
        with patch.object(dsa, "published_files", return_value=set(T_SRC) | {EXAMPLE}), \
             patch.object(dsa, "fetch_file", side_effect=AssertionError("should validate first")):
            with self.assertRaisesRegex(dsa.PipelineError, "does not match"):
                dsa.refresh("t14_15", "26", self.root)
        self.assertFalse((self.folder / "exercises" / EXAMPLE).exists())
        self.assertEqual(self.student.read_text(encoding="utf-8"), "// MY UNREPLACED WORK")

    def test_new_reference_download_fails_without_any_changes(self):
        mf = self.folder / "dsa-manifest.json"
        before = mf.read_bytes()
        with patch.object(dsa, "published_files", return_value=set(T_SRC) | {EXAMPLE, TEST}), \
             patch.object(dsa, "fetch_file", side_effect=dsa.PipelineError("network disconnected")):
            with self.assertRaisesRegex(dsa.PipelineError, "network disconnected"):
                dsa.refresh("t14_15", "26", self.root)
        self.assertEqual(before, mf.read_bytes())
        self.assertFalse((self.folder / "exercises" / EXAMPLE).exists())
        self.assertFalse((self.folder / "exercises" / TEST).exists())

    def test_corrupt_references_section_is_rejected_before_download(self):
        mf = self.folder / "dsa-manifest.json"
        record = json.loads(mf.read_text(encoding="utf-8"))
        record["files"]["references"] = "not-a-list"
        mf.write_text(json.dumps(record), encoding="utf-8")
        with patch.object(dsa, "published_files", return_value=set(T_SRC) | {EXAMPLE}), \
             patch.object(dsa, "fetch_file", side_effect=AssertionError("must not download")):
            with self.assertRaisesRegex(dsa.PipelineError, "Invalid references list"):
                dsa.refresh("t14_15", "26", self.root)
        self.assertFalse((self.folder / "exercises" / EXAMPLE).exists())
        self.assertEqual(self.student.read_text(encoding="utf-8"), "// MY UNREPLACED WORK")

    def test_week_requires_specific_assignment(self):
        with self.assertRaisesRegex(dsa.PipelineError, "requires an assignment"):
            dsa.refresh(None, "26", self.root, week=4)

    def test_refresh_all_prepared_workspaces(self):
        with patch.object(dsa, "published_files", return_value=set(X_SRC)), \
             patch.object(dsa, "fetch_file", side_effect=lambda filename, source: X_SRC[filename]):
            dsa.setup("X2", "studentid", "26", self.root)
        contents = {EXAMPLE: "public class TRAI_26_t14_15_example {}", X + "_example.java": "public class TRAI_26_X2_example {}"}
        with patch.object(dsa, "published_files", return_value=set(T_SRC) | set(X_SRC) | set(contents)), \
             patch.object(dsa, "fetch_file", side_effect=lambda filename, source: contents[filename]):
            self.assertEqual(dsa.refresh(None, "26", self.root), 2)
        self.assertTrue((self.folder / "exercises" / EXAMPLE).is_file())
        self.assertTrue((dsa.assignment_directory(self.root, "26", "X2") / "exercises" / (X + "_example.java")).is_file())


if __name__ == "__main__":
    unittest.main()
