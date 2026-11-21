"""Offline tests for week-by-week numbered tutorial support in v0.3."""
import contextlib
from io import StringIO
import importlib.util
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

MODULE = Path(__file__).resolve().parents[1] / "dsa.py"
spec = importlib.util.spec_from_file_location("dsa_tutorial_tests", MODULE)
dsa = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = dsa
spec.loader.exec_module(dsa)

PREFIX = "TRAI_26_t14_15"
SKELETON = '''public class TRAI_26_t14_15_skeleton {
  public TRAI_26_t14_15_skeleton() { }
  public static void main(String[] args) {
    System.out.println("tutorial:" + args.length + ":" + (args.length>0?args[0]:"none"));
  }
}'''
EXAMPLE = '''public class TRAI_26_t14_15_example {
  public static void main(String[] args) { System.out.println("example, not student"); }
}'''
FILES = {PREFIX + "_skeleton.java": SKELETON, PREFIX + "_example.java": EXAMPLE}


class TutorialTests(unittest.TestCase):
    def test_normalization_and_rejection(self):
        self.assertEqual(dsa.validate_inputs("T14_15", "student2", "26")[0], "t14_15")
        self.assertEqual(dsa.validate_inputs("t11_12_13", "student", "26")[0], "t11_12_13")
        self.assertEqual(dsa.validate_inputs("x5", "student", "26")[0], "X5")
        for x in ("t0", "t14__15", "t14_", "t14_0", "t../1", "t4/shell", "X0"):
            with self.subTest(x=x), self.assertRaises(dsa.PipelineError):
                dsa.validate_inputs(x, "student", "26")

    def test_tutorial_personalization_preserves_todos_and_updates_constructor(self):
        code = '// TODO exercise\n' + SKELETON
        filename, modified = dsa.personalize_tutorial(PREFIX, "studentid", code)
        self.assertEqual(filename, PREFIX + "_studentid.java")
        self.assertIn("public class TRAI_26_t14_15_studentid", modified)
        self.assertIn("public TRAI_26_t14_15_studentid()", modified)
        self.assertIn("// TODO exercise", modified)
        with self.assertRaises(dsa.PipelineError):
            dsa.personalize_tutorial(PREFIX, "studentid", "class Unexpected {}")

    def test_unpublished_tutorial_leaves_no_workspace(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(dsa, "published_files", return_value={"TRAI_26_t14_15_example.java"}):
            root = Path(temp)
            with self.assertRaisesRegex(dsa.PipelineError, "not listed"):
                dsa.setup("t14_15", "studentid", "26", root)
            self.assertFalse((root / "dsa1").exists())

    def test_setup_preserves_student_work_and_archives_examples(self):
        with tempfile.TemporaryDirectory() as temp, \
             patch.object(dsa, "published_files", return_value=set(FILES)), \
             patch.object(dsa, "fetch_file", side_effect=lambda name, source: FILES[name]):
            root = Path(temp)
            dest = dsa.setup("t14_15", "studentid", "26", root)
            solution = dest / "submission" / (PREFIX + "_studentid.java")
            self.assertTrue(solution.is_file())
            self.assertTrue((dest / "exercises" / (PREFIX + "_example.java")).is_file())
            self.assertTrue((dest / "exercises" / "originals" / (PREFIX + "_skeleton.java.txt")).is_file())
            manifest = json.loads((dest / "dsa-manifest.json").read_text(encoding="utf-8"))
            self.assertEqual((manifest["schema_version"], manifest["kind"], manifest["run_class"]),
                             (3, "tutorial", PREFIX + "_studentid"))
            solution.write_text("do not erase this", encoding="utf-8")
            with self.assertRaisesRegex(dsa.PipelineError, "Refusing to overwrite"):
                dsa.setup("t14_15", "studentid", "26", root)
            self.assertEqual(solution.read_text(encoding="utf-8"), "do not erase this")

    def test_list_statuses_and_local(self):
        files = {"TRAI_26_X3.java", "TRAI_26_X3_skeleton.java", "TRAI_26_X3_test.java",
                 "TRAI_26_t14_15_skeleton.java", "TRAI_26_t14_15_example.java",
                 "TRAI_26_t99_example.java"}
        with tempfile.TemporaryDirectory() as temp, patch.object(dsa, "published_files", return_value=files):
            root = Path(temp)
            dsa.assignment_directory(root, "26", "t14_15").mkdir(parents=True)
            buf = StringIO()
            with contextlib.redirect_stdout(buf):
                dsa.list_assignments("26", root=root)
            output = buf.getvalue()
            self.assertIn("X3: ready", output)
            self.assertIn("t14_15: ready (example, skeleton) [local workspace]", output)
            self.assertIn("t99: example/test only (no skeleton)", output)

    @unittest.skipUnless(shutil.which("javac") and shutil.which("java"), "JDK unavailable")
    def test_tutorial_end_to_end_main_and_arguments(self):
        with tempfile.TemporaryDirectory() as temp, \
             patch.object(dsa, "published_files", return_value=set(FILES)), \
             patch.object(dsa, "fetch_file", side_effect=lambda name, source: FILES[name]):
            root = Path(temp)
            dsa.setup("t14_15", "studentid", "26", root)
            buf = StringIO()
            with contextlib.redirect_stdout(buf):
                code = dsa.run("t14_15", "26", root, java_args=["10"])
            self.assertEqual(code, 0)
            output = buf.getvalue()
            self.assertIn("tutorial:1:10", output)
            self.assertNotIn("example, not student", output)
            self.assertIn("Correctness: NOT ASSESSED", output)

    @unittest.skipUnless(all(shutil.which(tool) for tool in ("javac", "java", "jar")), "JDK/jar unavailable")
    def test_tutorial_custom_jar_on_compilation_and_runtime_classpath(self):
        import subprocess
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            dependency_source = root / "src" / "fi" / "uef" / "cs" / "tra" / "Demo.java"
            dependency_source.parent.mkdir(parents=True)
            dependency_source.write_text('''package fi.uef.cs.tra;
                public class Demo { public String greet() { return "jar-dependency-ok"; } }''', encoding="utf-8")
            classes = root / "classes"
            classes.mkdir()
            subprocess.run(["javac", "-d", str(classes), str(dependency_source)], check=True)
            jar = root / "demo.jar"
            subprocess.run(["jar", "cf", str(jar), "-C", str(classes), "."], check=True)
            tutorial = '''import fi.uef.cs.tra.Demo;
                public class TRAI_26_t14_15_skeleton {
                  public static void main(String[] args) { System.out.println(new Demo().greet()); }
                }'''
            with patch.object(dsa, "published_files", return_value={PREFIX + "_skeleton.java"}), \
                 patch.object(dsa, "fetch_file", return_value=tutorial):
                dsa.setup("t14_15", "student", "26", root)
            buf = StringIO()
            with contextlib.redirect_stdout(buf):
                result = dsa.run("t14_15", "26", root, jar=jar)
            self.assertEqual(result, 0)
            self.assertIn("jar-dependency-ok", buf.getvalue())

    @unittest.skipUnless(shutil.which("javac") and shutil.which("java"), "JDK unavailable")
    def test_tutorial_failed_main_is_not_passed(self):
        bad_source = '''public class TRAI_26_t14_15_skeleton {
            public static void main(String[] args) { throw new RuntimeException("incomplete"); }
        }'''
        with tempfile.TemporaryDirectory() as temp, \
             patch.object(dsa, "published_files", return_value={PREFIX + "_skeleton.java"}), \
             patch.object(dsa, "fetch_file", return_value=bad_source):
            root = Path(temp)
            dsa.setup("t14_15", "student", "26", root)
            buf = StringIO()
            with contextlib.redirect_stdout(buf):
                code = dsa.run("t14_15", "26", root)
            self.assertEqual(code, 3)
            self.assertIn("main() process exit code: 1", buf.getvalue())


if __name__ == "__main__":
    unittest.main()
