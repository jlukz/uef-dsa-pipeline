#!/usr/bin/env python3
"""UEF DSA Pipeline v0.4.1-rc1: run DSA I X assignments and numbered tutorials.

Standard library only. Supports existing v0.1 workspaces without changing them.
Never overwrites student solutions. It does not solve assignments.
"""

import argparse
from datetime import datetime
from dataclasses import dataclass
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from urllib.error import HTTPError, URLError
from urllib.parse import urljoin, urlsplit
from urllib.request import Request, urlopen

SOURCE = "https://cs.uef.fi/pages/sjuva/tra1.esimerkit/"
DEFAULT_ROOT = Path("workspaces")
JAVA_LIMIT = 2_000_000
USER_AGENT = "UEF-DSA-Pipeline/0.4.1-rc1 (student utility)"
DEFAULT_YEAR = os.environ.get("DSA_YEAR", f"{datetime.now().year % 100:02d}")


class PipelineError(Exception):
    """A recoverable setup, validation, or execution error."""


def validate_inputs(assignment: str, user: str, year: str) -> tuple[str, str, str]:
    """Normalize safe X assignments and grouped tutorial IDs (e.g. t11_12_13)."""
    assignment = assignment.strip()
    if re.fullmatch(r"X[1-9][0-9]*", assignment, re.IGNORECASE):
        assignment = assignment.upper()
    elif re.fullmatch(r"t[1-9][0-9]*(?:_[1-9][0-9]*)*", assignment, re.IGNORECASE):
        assignment = "t" + assignment[1:]
    else:
        raise PipelineError("Assignment must be X1, X2, t4_5, t11_12_13, etc.")
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", user):
        raise PipelineError("User ID must contain letters, digits, or underscore, starting with a letter.")
    if not re.fullmatch(r"[0-9]{2}", year):
        raise PipelineError("Year must be two digits (e.g. 26).")
    return assignment, user, year


def is_tutorial(assignment: str) -> bool:
    return assignment.startswith("t")


def _read_url(url: str, max_bytes: int) -> bytes:
    req = Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urlopen(req, timeout=20) as response:
            data = response.read(max_bytes + 1)
    except HTTPError as exc:
        raise PipelineError(f"HTTP {exc.code} for {url} (possibly not published yet)") from exc
    except (URLError, TimeoutError, OSError) as exc:
        raise PipelineError(f"Download failed for {url}: {exc}") from exc
    if len(data) > max_bytes:
        raise PipelineError(f"File exceeds {max_bytes:,} bytes: {url}")
    return data


def fetch_file(filename: str, base_url: str = SOURCE) -> str:
    if Path(filename).name != filename or not re.fullmatch(r"[A-Za-z0-9_.-]+\.java", filename):
        raise PipelineError(f"Invalid Java filename: {filename}")
    data = _read_url(base_url.rstrip("/") + "/" + filename, JAVA_LIMIT)
    text = data.decode("utf-8-sig", errors="replace")
    if "<html" in text[:500].lower() or not re.search(r"\b(public|import|package)\b", text):
        raise PipelineError(f"Unexpected response: {filename} is not recognizable Java source.")
    return text


def fetch_optional_pdf(year: str, week: int, base_url: str = SOURCE) -> tuple[str, bytes] | None:
    filename = f"dsaI_{year}_de{week}.pdf"
    try:
        data = _read_url(base_url.rstrip("/") + "/" + filename, 12_000_000)
    except PipelineError as exc:
        print(f"Note: PDF not retrieved ({exc}). Continue without it.")
        return None
    if not data.startswith(b"%PDF-"):
        print(f"Note: {filename} was not a valid PDF. Skipping it.")
        return None
    return filename, data


def personalize(prefix: str, user: str, sources: dict[str, str]) -> dict[str, str]:
    """Customize only the skeleton class declaration and the test's mySolution constructor."""
    old_class = prefix + "_skeleton"
    new_class = prefix + "_" + user
    interface_name = prefix + ".java"
    skeleton_name = old_class + ".java"
    test_name = prefix + "_test.java"
    skeleton, count = re.subn(
        r"\bpublic\s+class\s+" + re.escape(old_class) + r"\b",
        "public class " + new_class,
        sources[skeleton_name],
    )
    if count != 1:
        raise PipelineError(f"Expected one public class declaration for {old_class}; found {count}.")
    # Constructors named after the old class must change too, if present.
    skeleton = re.sub(r"\b" + re.escape(old_class) + r"(?=\s*\()", new_class, skeleton)
    pattern = (r"(\bmySolution\s*=\s*new\s+)(" + re.escape(prefix)
               + r"_[A-Za-z0-9_]+)(\s*\()")
    test, count = re.subn(
        pattern, lambda m: m.group(1) + new_class + m.group(3), sources[test_name]
    )
    if count != 1:
        raise PipelineError("Could not find exactly one 'mySolution = new ...(' in the test.")
    return {
        interface_name: sources[interface_name],
        new_class + ".java": skeleton,
        test_name: test,
    }


def personalize_tutorial(prefix: str, user: str, skeleton: str) -> tuple[str, str]:
    """Rename a standalone tutorial class and any same-class constructors.

    The original skeleton remains archived as .java.txt. Do not change method
    bodies or the task's algorithmic TODOs.
    """
    old_class = prefix + "_skeleton"
    new_class = prefix + "_" + user
    pattern = r"\bpublic\s+class\s+" + re.escape(old_class) + r"\b"
    updated, count = re.subn(pattern, "public class " + new_class, skeleton)
    if count != 1:
        raise PipelineError(
            f"Expected one public class declaration for {old_class}; found {count}. "
            "Cannot safely personalize this tutorial."
        )
    # Constructors (if the source has any) must also match the renamed class.
    updated = re.sub(r"\b" + re.escape(old_class) + r"(?=\s*\()", new_class, updated)
    return new_class + ".java", updated


def published_files(source: str = SOURCE) -> set[str]:
    html = _read_url(source, 2_000_000).decode("utf-8", errors="replace")
    parser = _DirectoryLinks()
    parser.feed(html)
    return parser.files


def assignment_directory(root: Path, year: str, assignment: str) -> Path:
    return root / "dsa1" / f"20{year}" / assignment


def setup(assignment: str, user: str, year: str, root: Path,
          source: str = SOURCE, week: int | None = None) -> Path:
    assignment, user, year = validate_inputs(assignment, user, year)
    prefix = f"TRAI_{year}_{assignment}"
    destination = assignment_directory(root, year, assignment)
    if destination.exists():
        raise PipelineError(f"{destination} already exists. Refusing to overwrite student work.")

    tutorial = is_tutorial(assignment)
    extra_sources: dict[str, str] = {}
    if tutorial:
        # Discover instead of constructing imaginary future-week filenames.
        available = published_files(source)
        skeleton_name = f"{prefix}_skeleton.java"
        if skeleton_name not in available:
            raise PipelineError(
                f"{assignment} skeleton is not listed on the UEF server for {year}. "
                "It may not be published yet, or it may have a different filename. "
                "Run 'py dsa.py list --year " + year + "' to see what's available."
            )
        print(f"Downloading tutorial {prefix} from UEF ...")
        skeleton = fetch_file(skeleton_name, source)
        print(f"  received {skeleton_name}")
        solution_name, solution_code = personalize_tutorial(prefix, user, skeleton)
        for suffix in ("_example.java", "_test.java"):
            name = prefix + suffix
            if name in available:
                extra_sources[name] = fetch_file(name, source)
                print(f"  received reference {name}")
    else:
        names = [f"{prefix}.java", f"{prefix}_skeleton.java", f"{prefix}_test.java"]
        print(f"Downloading {prefix} from UEF ...")
        sources = {}
        for name in names:
            sources[name] = fetch_file(name, source)
            print(f"  received {name}")
        processed = personalize(prefix, user, sources)
        solution_name, solution_code = f"{prefix}_{user}.java", processed[f"{prefix}_{user}.java"]
    pdf = fetch_optional_pdf(year, week, source) if week is not None else None

    destination.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=f".{assignment}-staging-", dir=destination.parent))
    try:
        exercises = staging / "exercises"
        originals = exercises / "originals"
        submission = staging / "submission"
        originals.mkdir(parents=True)
        submission.mkdir()
        (submission / solution_name).write_text(solution_code, encoding="utf-8")
        if tutorial:
            # Optional instructor examples are for reference, NOT student tests.
            # Store raw Java with their own names, but do not compile or run them.
            for name, code in extra_sources.items():
                (exercises / name).write_text(code, encoding="utf-8")
            (originals / (skeleton_name + ".txt")).write_text(skeleton, encoding="utf-8")
            manifest = {
                "schema_version": 3, "layout": "split", "kind": "tutorial",
                "course": "dsa1", "year": f"20{year}", "assignment": assignment,
                "user_id": user, "source": source, "run_class": solution_name[:-5],
                "files": {"solution": f"submission/{solution_name}",
                          "references": [f"exercises/{n}" for n in sorted(extra_sources)]},
            }
        else:
            interface_name, test_name = f"{prefix}.java", f"{prefix}_test.java"
            (exercises / interface_name).write_text(processed[interface_name], encoding="utf-8")
            (exercises / test_name).write_text(processed[test_name], encoding="utf-8")
            (originals / f"{prefix}_skeleton.java.txt").write_text(sources[f"{prefix}_skeleton.java"], encoding="utf-8")
            (originals / f"{test_name}.txt").write_text(sources[test_name], encoding="utf-8")
            manifest = {
                "schema_version": 2, "layout": "split", "kind": "x",
                "course": "dsa1", "year": f"20{year}", "assignment": assignment,
                "user_id": user, "test_class": test_name.removesuffix(".java"),
                "source": source,
                "files": {"interface": f"exercises/{interface_name}",
                          "test": f"exercises/{test_name}",
                          "solution": f"submission/{solution_name}"},
            }
        if pdf:
            (exercises / pdf[0]).write_bytes(pdf[1])
        (staging / "dsa-manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        if destination.exists():
            raise PipelineError(f"{destination} was created while downloading; refusing to overwrite it.")
        staging.rename(destination)
    finally:
        if staging.exists():
            shutil.rmtree(staging)
    print(f"\nReady: {destination}")
    print(f"Edit: {destination / 'submission' / solution_name}")
    print(f"Then run: py dsa.py run {assignment} --year {year}")
    if tutorial:
        print("Note: Tutorial main() is a demonstration, not an automatic correctness test.")
    return destination


@dataclass(frozen=True)
class TestReport:
    status: str  # PASS, FAIL, or UNKNOWN
    correct: int | None = None
    total: int | None = None
    suite: str | None = None  # extra, random, individual; controls the accuracy of labels


def parse_test_output(output: str) -> TestReport:
    """Parse recognized UEF test output; never infer correctness from exit code 0."""
    # The instructor uses several result formats across X assignments.
    # X1/X2: "Out of 52 extra tests, 21 were correct."
    # X4:    "Out of 57 random tests, 26 were correct."
    summaries = list(re.finditer(
        r"Out\s+of\s+(\d+)\s+(extra|random)\s+tests,\s*(\d+)\s+were\s+correct\.?",
        output, flags=re.IGNORECASE))
    # X5-style instructor tests use individual boolean results rather than a
    # final "Out of ..." count. Only match standalone test-result lines; do
    # not confuse unrelated words such as "Ascending order ok" with a pass.
    boolean_results = re.findall(r"^\s*Test\s+ok\s*:\s*(true|false)\b",
                                 output, flags=re.IGNORECASE | re.MULTILINE)
    explicit_failure = bool(re.search(
        r"Wrong\s+result\b|Some\s+tests\s+had\s+errors|\bTest\s+failed\b|^\s*Some\s+errors\s*$",
        output, flags=re.IGNORECASE | re.MULTILINE))
    any_false = any(result.lower() == "false" for result in boolean_results)
    if summaries:
        match = summaries[-1]
        total, suite, correct = int(match.group(1)), match.group(2).lower(), int(match.group(3))
        if total > 0 and 0 <= correct <= total:
            return TestReport("FAIL" if correct < total or explicit_failure or any_false else "PASS",
                              correct, total, suite)
    if boolean_results:
        correct = sum(result.lower() == "true" for result in boolean_results)
        total = len(boolean_results)
        return TestReport("FAIL" if correct < total or explicit_failure else "PASS",
                          correct, total, "individual")
    return TestReport("FAIL" if explicit_failure else "UNKNOWN")


def _sources_from_manifest(folder: Path, manifest: dict, year: str, assignment: str) -> list[Path]:
    prefix = f"TRAI_{year}_{assignment}"
    if manifest.get("layout") == "split":
        paths = [folder / "exercises" / f"{prefix}.java",
                 folder / "submission" / f"{prefix}_{manifest['user_id']}.java",
                 folder / "exercises" / f"{prefix}_test.java"]
    else:  # v0.1 workspaces have three .java files at the top level
        paths = [folder / f"{prefix}.java",
                 folder / f"{prefix}_{manifest['user_id']}.java",
                 folder / f"{prefix}_test.java"]
    missing = [str(p) for p in paths if not p.is_file()]
    if missing:
        raise PipelineError("Expected Java source missing:\n  " + "\n  ".join(missing))
    return paths


def _jar_path(explicit: Path | None) -> Path | None:
    jar = explicit if explicit is not None else Path(__file__).resolve().parent / "lib" / "tra2017.jar"
    jar = jar.expanduser().resolve()
    if explicit is not None and not jar.is_file():
        raise PipelineError(f"JAR not found: {jar}")
    return jar if jar.is_file() else None


def _run_x(assignment: str, year: str, root: Path, jar: Path | None = None) -> int:
    assignment, _, year = validate_inputs(assignment, "student", year)
    folder = assignment_directory(root, year, assignment)
    manifest_file = folder / "dsa-manifest.json"
    if not manifest_file.is_file():
        raise PipelineError(f"Missing workspace at {folder}. Run setup first.")
    try:
        manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as exc:
        raise PipelineError(f"Cannot read {manifest_file}: {exc}") from exc
    if manifest.get("assignment") != assignment or manifest.get("year") != f"20{year}":
        raise PipelineError("Workspace manifest does not match requested assignment/year.")
    user = manifest.get("user_id", "")
    _, user, _ = validate_inputs(assignment, user, year)
    expected_test = f"TRAI_{year}_{assignment}_test"
    if manifest.get("test_class") != expected_test:
        raise PipelineError(f"Unexpected test class in manifest: {manifest.get('test_class')!r}")
    sources = _sources_from_manifest(folder, manifest, year, assignment)

    # Only clean our own dedicated compiler output, never student sources.
    build = folder / ".dsa-build"
    if build.exists():
        if not build.is_dir() or build.is_symlink():
            raise PipelineError(f"Unsafe build output path: {build}")
        shutil.rmtree(build)
    build.mkdir()
    dep = _jar_path(jar)
    classpath = os.pathsep.join([str(build.resolve())] + ([str(dep)] if dep else []))
    compile_cmd = ["javac", "-encoding", "UTF-8", "-cp", classpath,
                   "-d", str(build.resolve()), *[str(p.resolve()) for p in sources]]
    print(f"Compiling {assignment} ({'split X-workspace' if manifest.get('layout') == 'split' else 'legacy v0.1'}) ...")
    try:
        compiled = subprocess.run(compile_cmd, capture_output=True, text=True, encoding="utf-8",
                                  errors="replace", timeout=90)
    except FileNotFoundError as exc:
        raise PipelineError("javac not found. Install a JDK and verify 'javac -version'.") from exc
    except subprocess.TimeoutExpired:
        print("[ERROR] Java compilation timed out.")
        return 3
    if compiled.stdout:
        print(compiled.stdout, end="" if compiled.stdout.endswith("\n") else "\n")
    if compiled.stderr:
        print(compiled.stderr, file=sys.stderr, end="" if compiled.stderr.endswith("\n") else "\n")
    if compiled.returncode:
        print("[ERROR] Compilation failed. If imports mention fi.uef.cs.tra, put tra2017.jar in lib/ or use --jar PATH.")
        return 3
    print("[OK] Compilation succeeded. Running instructor-provided tests ...\n")
    try:
        result = subprocess.run(["java", "-cp", classpath, expected_test], capture_output=True,
                                text=True, encoding="utf-8", errors="replace", timeout=120)
    except FileNotFoundError as exc:
        raise PipelineError("java not found. Install a JDK and verify 'java -version'.") from exc
    except subprocess.TimeoutExpired:
        print("[ERROR] Java test process timed out.")
        return 3
    if result.stdout:
        print(result.stdout, end="" if result.stdout.endswith("\n") else "\n")
    if result.stderr:
        print(result.stderr, file=sys.stderr, end="" if result.stderr.endswith("\n") else "\n")
    report = parse_test_output(result.stdout + "\n" + result.stderr)
    print("\n---------------- UEF DSA REPORT ----------------")
    print("[OK] Java sources compiled")
    print(f"[{'OK' if result.returncode == 0 else 'ERROR'}] Test process exit code: {result.returncode}")
    if report.total is not None:
        suite_label = {"extra": "Extra tests", "random": "Random tests",
                       "individual": "Reported tests"}.get(report.suite, "Assignment tests")
        print(f"{suite_label}: {report.correct}/{report.total} correct ({100*report.correct/report.total:.1f}%)")
        if report.suite == "random" and re.search(
                r"^\s*(?:Correct result|Not correct result)\s*$", result.stdout,
                flags=re.IGNORECASE | re.MULTILINE):
            print("Note: The course also ran initial/fixed tests not included in this random-test total.")
    print(f"Assignment correctness: {report.status}")
    if report.status == "UNKNOWN":
        print("Could not determine correctness from this test format; read its output above.")
    elif report.status == "FAIL":
        print("The runner worked; one or more assignment tests reported incorrect results.")
    print("------------------------------------------------")
    if result.returncode != 0:
        return 3
    return 2 if report.status == "FAIL" else 0  # UNKNOWN is not claimed as PASS.



def _run_tutorial(assignment: str, year: str, root: Path,
                  jar: Path | None = None, java_args: list[str] | None = None) -> int:
    folder = assignment_directory(root, year, assignment)
    manifest_file = folder / "dsa-manifest.json"
    if not manifest_file.is_file():
        raise PipelineError(f"Missing workspace at {folder}. Run setup first.")
    try:
        manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as exc:
        raise PipelineError(f"Cannot read {manifest_file}: {exc}") from exc
    if (manifest.get("kind") != "tutorial" or manifest.get("assignment") != assignment
            or manifest.get("year") != f"20{year}"):
        raise PipelineError("Tutorial workspace manifest does not match the request.")
    _, user, _ = validate_inputs(assignment, manifest.get("user_id", ""), year)
    prefix = f"TRAI_{year}_{assignment}"
    expected_class = f"{prefix}_{user}"
    if manifest.get("run_class") != expected_class:
        raise PipelineError("Tutorial run class in manifest does not match the student class.")
    source = folder / "submission" / f"{expected_class}.java"
    if not source.is_file():
        raise PipelineError(f"Missing student Java file: {source}")
    build = folder / ".dsa-build"
    if build.exists():
        if not build.is_dir() or build.is_symlink():
            raise PipelineError(f"Unsafe build output path: {build}")
        shutil.rmtree(build)
    build.mkdir()
    dep = _jar_path(jar)
    classpath = os.pathsep.join([str(build.resolve())] + ([str(dep)] if dep else []))
    print(f"Compiling {assignment} tutorial (student class) ...")
    try:
        compiled = subprocess.run(
            ["javac", "-encoding", "UTF-8", "-cp", classpath, "-d", str(build.resolve()), str(source.resolve())],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=90)
    except FileNotFoundError as exc:
        raise PipelineError("javac not found. Install a JDK and verify 'javac -version'.") from exc
    except subprocess.TimeoutExpired:
        print("[ERROR] Tutorial compilation timed out.")
        return 3
    if compiled.stdout:
        print(compiled.stdout, end="" if compiled.stdout.endswith("\n") else "\n")
    if compiled.stderr:
        print(compiled.stderr, file=sys.stderr, end="" if compiled.stderr.endswith("\n") else "\n")
    if compiled.returncode:
        print("[ERROR] Tutorial compilation failed. If imports mention fi.uef.cs.tra, "
              "put tra2017.jar in lib/ or use --jar PATH.")
        return 3
    print("[OK] Compilation succeeded. Running student main() ...\n")
    try:
        result = subprocess.run(
            ["java", "-cp", classpath, expected_class, *(java_args or [])],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
    except FileNotFoundError as exc:
        raise PipelineError("java not found. Install a JDK and verify 'java -version'.") from exc
    except subprocess.TimeoutExpired:
        print("[ERROR] Tutorial main() timed out (possible infinite loop in unfinished solution).")
        return 3
    if result.stdout:
        print(result.stdout, end="" if result.stdout.endswith("\n") else "\n")
    if result.stderr:
        print(result.stderr, file=sys.stderr, end="" if result.stderr.endswith("\n") else "\n")
    print("\n---------------- UEF DSA REPORT ----------------")
    print("[OK] Tutorial Java source compiled")
    print(f"[{'OK' if result.returncode == 0 else 'ERROR'}] main() process exit code: {result.returncode}")
    print("Correctness: NOT ASSESSED (no instructor correctness test was run).")
    if result.returncode:
        print("The tutorial may still contain unfinished TODOs or runtime errors; check the output above.")
    print("------------------------------------------------")
    return 3 if result.returncode else 0


def run(assignment: str, year: str, root: Path, jar: Path | None = None,
        java_args: list[str] | None = None) -> int:
    assignment, _, year = validate_inputs(assignment, "student", year)
    if is_tutorial(assignment):
        return _run_tutorial(assignment, year, root, jar, java_args)
    if java_args:
        raise PipelineError("--arg is supported for numbered tutorial main() programs, not X test harnesses.")
    return _run_x(assignment, year, root, jar)


class _DirectoryLinks(HTMLParser):
    def __init__(self):
        super().__init__()
        self.files: set[str] = set()

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag != "a":
            return
        href = dict(attrs).get("href")
        if href and re.fullmatch(r"TRAI_\d{2}_[A-Za-z0-9_]+\.java", href):
            self.files.add(href)


def list_assignments(year: str, source: str = SOURCE, root: Path = DEFAULT_ROOT) -> None:
    if not re.fullmatch(r"\d{2}", year):
        raise PipelineError("Year must be two digits.")
    available = published_files(source)
    prefix = f"TRAI_{year}_"
    x_tasks = sorted({re.match(r"X\d+", f[len(prefix):]).group(0)
                      for f in available if f.startswith(prefix) and re.match(r"X\d+", f[len(prefix):])},
                     key=lambda x: int(x[1:]))
    print(f"UEF DSA I {year} — currently published files (not a schedule of future releases)")
    print("\nX assignments:")
    if not x_tasks:
        print("  None currently discovered.")
    for task in x_tasks:
        required = [f"{prefix}{task}.java", f"{prefix}{task}_skeleton.java", f"{prefix}{task}_test.java"]
        missing = [f for f in required if f not in available]
        local = " [local workspace]" if assignment_directory(root, year, task).is_dir() else ""
        print(f"  {task}: {'ready' if not missing else 'partial; missing ' + ', '.join(missing)}{local}")
    tutorials: dict[str, set[str]] = {}
    pattern = re.compile(r"^" + re.escape(prefix) + r"(t[1-9]\d*(?:_[1-9]\d*)*)_(skeleton|example|test)\.java$")
    for file in available:
        m = pattern.fullmatch(file)
        if m:
            tutorials.setdefault(m.group(1), set()).add(m.group(2))
    print("\nNumbered tutorials:")
    if not tutorials:
        print("  None currently discovered.")
    for task in sorted(tutorials, key=lambda t: [int(x) for x in re.findall(r"\d+", t)]):
        kinds = tutorials[task]
        status = "ready" if "skeleton" in kinds else "example/test only (no skeleton)"
        local = " [local workspace]" if assignment_directory(root, year, task).is_dir() else ""
        print(f"  {task}: {status} ({', '.join(sorted(kinds))}){local}")
    print("\nNote: Files appear week by week. A missing tutorial may not have been published yet.")



def _task_catalog(files: set[str], year: str) -> dict[str, dict[str, object]]:
    """Classify currently listed course files, without assuming a week schedule."""
    prefix = f"TRAI_{year}_"
    catalog: dict[str, dict[str, object]] = {}
    x_pattern = re.compile(r"^" + re.escape(prefix) + r"(X[1-9]\d*)_(skeleton|test|example)\.java$")
    x_interface = re.compile(r"^" + re.escape(prefix) + r"(X[1-9]\d*)\.java$")
    tutorial_pattern = re.compile(r"^" + re.escape(prefix)
                                  + r"(t[1-9]\d*(?:_[1-9]\d*)*)_(skeleton|example|test)\.java$")
    for filename in files:
        m = x_interface.fullmatch(filename)
        if m:
            catalog.setdefault(m.group(1), {"kind": "x", "parts": set()})["parts"].add("interface")
            continue
        m = x_pattern.fullmatch(filename)
        if m:
            catalog.setdefault(m.group(1), {"kind": "x", "parts": set()})["parts"].add(m.group(2))
            continue
        m = tutorial_pattern.fullmatch(filename)
        if m:
            catalog.setdefault(m.group(1), {"kind": "tutorial", "parts": set()})["parts"].add(m.group(2))
    return catalog


def _task_order(name: str) -> tuple[int, tuple[int, ...]]:
    return (0 if name.startswith("X") else 1, tuple(int(x) for x in re.findall(r"\d+", name)))


def _local_workspaces(root: Path, year: str) -> dict[str, Path]:
    """Discover prepared directories only; never invent assignments for later weeks."""
    home = root / "dsa1" / f"20{year}"
    if not home.is_dir():
        return {}
    found = {}
    for folder in home.iterdir():
        if folder.is_dir() and not folder.is_symlink() and (folder / "dsa-manifest.json").is_file():
            try:
                assignment, _, _ = validate_inputs(folder.name, "student", year)
            except PipelineError:
                continue
            if assignment == folder.name:
                found[assignment] = folder
    return found


def _load_prepared_manifest(folder: Path, assignment: str, year: str) -> dict:
    path = folder / "dsa-manifest.json"
    if path.is_symlink() or not path.is_file():
        raise PipelineError(f"Missing or unsafe workspace manifest at {folder}.")
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise PipelineError(f"Cannot read {path}: {exc}") from exc
    if not isinstance(value, dict) or value.get("assignment") != assignment or value.get("year") != f"20{year}":
        raise PipelineError(f"Workspace manifest does not match {assignment} / 20{year}.")
    kind = "tutorial" if is_tutorial(assignment) else "x"
    if value.get("kind", "x") != kind:
        raise PipelineError(f"Workspace kind does not match {assignment}.")
    # v0.1 flat workspaces are supported by run(), but not modified by refresh.
    if value.get("layout") != "split":
        raise PipelineError(f"Refresh requires a split v0.2+ workspace: {folder}. Run remains supported.")
    return value


def _possible_new_references(assignment: str, year: str, online: set[str]) -> list[str]:
    """Whitelist inert references; NEVER update an executable/test that setup patched."""
    prefix = f"TRAI_{year}_{assignment}"
    suffixes = ("_example.java", "_test.java") if is_tutorial(assignment) else ("_example.java",)
    return [prefix + ending for ending in suffixes if prefix + ending in online]


def status(year: str, root: Path = DEFAULT_ROOT, source: str = SOURCE,
           offline: bool = False) -> None:
    if not re.fullmatch(r"\d{2}", year):
        raise PipelineError("Year must be two digits (e.g. 26).")
    local = _local_workspaces(root, year)
    print(f"UEF DSA I — 20{year} workspace status")
    if offline:
        print("Offline view: publication status unknown (no network request).")
        for name in sorted(local, key=_task_order):
            print(f"  {name:<12} local workspace (remote status unchecked)")
        if not local:
            print("  No prepared local workspaces.")
        return
    online = published_files(source)
    catalog = _task_catalog(online, year)
    print("Current server listing (not a schedule of future releases):")
    names = sorted(set(catalog) | set(local), key=_task_order)
    if not names:
        print("  No currently listed assignments or local workspaces.")
    for name in names:
        entry = catalog.get(name)
        if entry is None:
            publication = "not currently listed"
        elif entry["kind"] == "x":
            required = {"interface", "skeleton", "test"}
            missing = required - entry["parts"]
            publication = "published/ready" if not missing else "partial (missing " + ", ".join(sorted(missing)) + ")"
        else:
            publication = "published/ready" if "skeleton" in entry["parts"] else "partial (no skeleton)"
        prepared = "prepared" if name in local else "not prepared"
        update = ""
        if name in local:
            pending = [name_ for name_ in _possible_new_references(name, year, online)
                       if not (local[name] / "exercises" / name_).exists()]
            if pending:
                update = f"; {len(pending)} new reference(s) available"
        print(f"  {name:<12} {publication}; {prepared}{update}")
    print("A file not listed may be unpublished, renamed, or temporarily unavailable.")


def _stage_reference_bytes(filename: str, source: str) -> bytes:
    """Retrieve and validate Java reference content without altering a workspace."""
    # fetch_file applies the existing size, filename, and HTML protections.
    return fetch_file(filename, source).encode("utf-8")


def _refresh_one(folder: Path, assignment: str, year: str, online: set[str],
                 source: str, week: int | None, dry_run: bool) -> tuple[int, int]:
    manifest = _load_prepared_manifest(folder, assignment, year)
    exercises = folder / "exercises"
    if not exercises.is_dir() or exercises.is_symlink():
        raise PipelineError(f"Missing or unsafe exercises directory: {exercises}")
    # Validate the manifest fully BEFORE downloading or installing files.
    files = manifest.get("files", {})
    if not isinstance(files, dict):
        raise PipelineError("Invalid workspace files section in manifest.")
    existing = files.get("references", [])
    if not isinstance(existing, list) or any(not isinstance(x, str) for x in existing):
        raise PipelineError("Invalid references list in manifest.")
    refs = _possible_new_references(assignment, year, online)
    filename_pdf = f"dsaI_{year}_de{week}.pdf" if week is not None else None
    if filename_pdf is not None:
        refs.append(filename_pdf)

    pending = []
    skipped = 0
    for name in refs:
        target = exercises / name
        if target.is_symlink():
            raise PipelineError(f"Unsafe reference path (symbolic link): {target}")
        if target.exists():
            skipped += 1
            continue
        pending.append(name)

    if dry_run:
        for name in pending:
            print(f"  [NEW] {name}" if not name.endswith(".pdf") else f"  [CHECK PDF] {name} (publication not verified)")
        if not pending:
            print("  No newly listed references to add.")
        return 0, skipped

    downloads: dict[str, bytes] = {}
    for name in pending:
        if name.endswith(".java"):
            downloads[name] = _stage_reference_bytes(name, source)
        else:
            try:
                data = _read_url(source.rstrip("/") + "/" + name, 12_000_000)
            except PipelineError as exc:
                print(f"  [SKIP PDF] {name}: {exc}")
                continue
            if not data.startswith(b"%PDF-"):
                print(f"  [SKIP PDF] {name}: server did not return a PDF")
                continue
            downloads[name] = data

    # Stage every download before any is installed. New files are created with
    # exclusive mode: no overwrite even if another process creates a path.
    new_count = 0
    for name, data in downloads.items():
        target = exercises / name
        try:
            with target.open("xb") as handle:
                handle.write(data)
        except FileExistsError:
            print(f"  [SKIP] {name} appeared locally; kept the existing file")
            skipped += 1
            continue
        new_count += 1
        print(f"  [ADDED] {name}")

    # Update the manifest as an index of reference files, never the solution.
    present = [f"exercises/{name}" for name in refs if (exercises / name).is_file()]
    merged = sorted(set(existing) | set(present))
    if merged != existing:
        files["references"] = merged
        manifest_file = folder / "dsa-manifest.json"
        fd, temporary = tempfile.mkstemp(prefix=".manifest-", suffix=".json", dir=folder)
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as out:
                json.dump(manifest, out, indent=2)
                out.write("\n")
            os.replace(temporary, manifest_file)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)
    if not downloads and not pending:
        print("  Already up to date for supported reference filenames.")
    elif new_count == 0:
        print("  No new files saved.")
    return new_count, skipped


def refresh(assignment: str | None, year: str, root: Path = DEFAULT_ROOT,
            source: str = SOURCE, week: int | None = None, dry_run: bool = False) -> int:
    if not re.fullmatch(r"\d{2}", year):
        raise PipelineError("Year must be two digits (e.g. 26).")
    if week is not None and not 1 <= week <= 52:
        raise PipelineError("Week must be between 1 and 52.")
    if week is not None and not assignment:
        raise PipelineError("--week requires an assignment ID to avoid copying a PDF into every workspace.")
    local = _local_workspaces(root, year)
    if assignment:
        assignment, _, year = validate_inputs(assignment, "student", year)
        target = assignment_directory(root, year, assignment)
        if assignment not in local:
            raise PipelineError(f"No prepared workspace at {target}. Run setup first if published.")
        selected = {assignment: target}
    else:
        selected = local
    if not selected:
        print("No prepared local workspaces to refresh. Use setup for published tasks.")
        return 0
    online = published_files(source)
    print("Checking currently published references; existing files and solutions will NEVER be overwritten.")
    if dry_run:
        print("DRY RUN — nothing will be downloaded or changed.")
    updated = 0
    for name in sorted(selected, key=_task_order):
        print(f"\n{name}:")
        added, _ = _refresh_one(selected[name], name, year, online, source, week, dry_run)
        updated += added
    print(f"\nRefresh complete: {updated} new file(s) saved" if not dry_run else "\nDry run complete; no files changed.")
    print("Existing references are left intact, even if the instructor changes them online.")
    return updated


def doctor() -> int:
    """Report local prerequisites without accessing the network or changing files."""
    print("UEF DSA Pipeline — local environment check (no network request)")
    python_ok = sys.version_info >= (3, 10)
    print(f"[{'OK' if python_ok else 'ERROR'}] Python {sys.version.split()[0]} (3.10+ required)")
    java_ok = True
    for executable in ("java", "javac"):
        path = shutil.which(executable)
        if not path:
            print(f"[ERROR] {executable} not found on PATH. Install a JDK and restart the terminal.")
            java_ok = False
            continue
        try:
            result = subprocess.run([executable, "-version"], capture_output=True,
                                    text=True, encoding="utf-8", errors="replace", timeout=10)
        except (OSError, subprocess.TimeoutExpired) as exc:
            print(f"[ERROR] Could not execute {executable}: {exc}")
            java_ok = False
            continue
        version = (result.stdout or result.stderr).splitlines()
        print(f"[{'OK' if result.returncode == 0 else 'ERROR'}] {executable}: "
              f"{version[0] if version else '(no version output)'}")
        if result.returncode != 0:
            java_ok = False
    dep = Path(__file__).resolve().parent / "lib" / "tra2017.jar"
    print(f"[{'OK' if dep.is_file() else 'OPTIONAL'}] UEF course JAR: "
          f"{dep if dep.is_file() else 'not installed (needed by some assignments)'}")
    print("[INFO] Network/download access is not checked; try 'list' when online.")
    return 0 if python_ok and java_ok else 1


def main() -> int:
    parser = argparse.ArgumentParser(description="UEF DSA I Pipeline v0.4.1-rc1 (X assignments + numbered tutorials)")
    subs = parser.add_subparsers(dest="command", required=True)
    subs.add_parser("doctor", help="Check local Python, Java and course-library prerequisites")
    p_setup = subs.add_parser("setup", help="Download/personalize a published X assignment or numbered tutorial")
    p_setup.add_argument("assignment", help="X1, X2, t4_5, t11_12_13, ...")
    p_setup.add_argument("--user", help="Student username (or set DSA_USER environment variable)")
    p_setup.add_argument("--year", default=DEFAULT_YEAR, help="Two-digit course year (default: current year or DSA_YEAR)")
    p_setup.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    p_setup.add_argument("--week", type=int, choices=range(1, 53), metavar="1..52", help="Optionally try downloading weekly PDF")
    p_run = subs.add_parser("run", help="Run X instructor tests, or compile/run tutorial main()")
    p_run.add_argument("assignment")
    p_run.add_argument("--year", default=DEFAULT_YEAR)
    p_run.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    p_run.add_argument("--jar", type=Path, help="Path to tra2017.jar; autodetects lib/tra2017.jar")
    p_run.add_argument("--arg", action="append", default=[], help="Pass an argument to tutorial main(); repeat for more")
    p_list = subs.add_parser("list", help="Discover currently published X assignments and tutorials")
    p_list.add_argument("--year", default=DEFAULT_YEAR)
    p_list.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    p_status = subs.add_parser("status", help="Show server publication status versus prepared local workspaces")
    p_status.add_argument("--year", default=DEFAULT_YEAR)
    p_status.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    p_status.add_argument("--offline", action="store_true", help="Only inspect local workspaces")
    p_refresh = subs.add_parser("refresh", help="Safely add newly published reference files to existing workspaces")
    p_refresh.add_argument("assignment", nargs="?", help="Optional task ID; omit to refresh all prepared tasks")
    p_refresh.add_argument("--year", default=DEFAULT_YEAR)
    p_refresh.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    p_refresh.add_argument("--week", type=int, choices=range(1, 53), metavar="1..52", help="Also check for a specific weekly PDF")
    p_refresh.add_argument("--dry-run", action="store_true", help="Preview candidate files without saving anything")
    args = parser.parse_args()
    try:
        if args.command == "doctor":
            return doctor()
        if args.command == "setup":
            username = args.user or os.environ.get("DSA_USER")
            if not username:
                raise PipelineError("Missing student username: use --user YOUR_ID (or set DSA_USER).")
            setup(args.assignment, username, args.year, args.root, week=args.week)
            return 0
        if args.command == "run":
            return run(args.assignment, args.year, args.root, args.jar, args.arg)
        if args.command == "list":
            list_assignments(args.year, root=args.root)
            return 0
        if args.command == "status":
            status(args.year, root=args.root, offline=args.offline)
            return 0
        if args.command == "refresh":
            refresh(args.assignment, args.year, root=args.root, week=args.week, dry_run=args.dry_run)
            return 0
    except PipelineError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
