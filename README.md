# UEF DSA Pipeline — v0.4.1 Release Candidate 1

A small, **unofficial** Python command-line tool that prepares and runs Java exercises from the University of Eastern Finland (UEF) **Data Structures and Algorithms I** course. It is not affiliated with UEF. It does not solve assignments or submit work. Course resources appear progressively during the semester; the tool only works with files currently published on the course server.

**Current scope:** DSA I X assignments and numbered tutorials, e.g. `X3`, `t4_5`, `t11_12_13`. DSA II is not supported. Tested on Windows 11 with the 2026 course materials; automated tests also run on Linux, and the included GitHub Actions workflow is configured for Windows, macOS and Linux (workflow execution still needs to be verified after publishing).

## Requirements

- **Python 3.10 or newer.** No `pip install` or third-party Python packages needed.
- A **Java Development Kit (JDK)** with `java` and `javac` on your PATH. JDK 21 is a suitable choice.
- Internet connection for `list`, `setup`, online `status`, and `refresh`.
- Some course exercises (such as X4) require UEF's [`tra2017.jar`](https://cs.uef.fi/pages/sjuva/tra2017.jar). Obtain it from the official course source and place it in `lib/tra2017.jar`. This repository does not redistribute it.

## Quick start (Windows PowerShell)

Download and extract the release ZIP, open the **extracted project folder** in VS Code, then use **Terminal → New Terminal**. **Do not paste `.gitignore` lines into PowerShell**; they belong in the `.gitignore` file.

```powershell
py --version
java -version
javac -version
py dsa.py doctor
py dsa.py list --year 26
py dsa.py setup X3 --user YOUR_ID --year 26
py dsa.py run X3 --year 26
```

Replace `YOUR_ID` with your university username; don't include your email domain. The username becomes part of your personalized Java class name. `setup` will refuse to overwrite a prepared workspace, to protect your edits. To prepare a grouped tutorial:

```powershell
py dsa.py setup t14_15 --user YOUR_ID --year 26
py dsa.py run t14_15 --year 26
```

**macOS / Linux:** use `python3` in place of `py` and the same commands. Ensure your JDK is available on PATH. For courses other than 2026, replace `--year 26` with the appropriate two-digit year. When omitted, the year defaults to the computer's current year (or `DSA_YEAR` if configured).

### Optional: avoid repeating the username

For your current PowerShell session:

```powershell
$env:DSA_USER = 'YOUR_ID'
py dsa.py setup X2 --year 26
```

Or keep using `--user`. The tool does not store a global user profile. There is **no hardcoded student username** in the application.

## Working with weekly releases

```powershell
py dsa.py status --year 26                # Published vs prepared
py dsa.py status --year 26 --offline      # No network access
py dsa.py refresh --year 26 --dry-run     # Preview possible new references
py dsa.py refresh t14_15 --year 26       # Add newly published references
py dsa.py refresh t14_15 --year 26 --week 4  # Also try an optional week PDF
```

`refresh` only adds new, recognized reference files, and will **never overwrite** your edited solution or previously downloaded reference files. It does not automatically fetch, merge or execute updated instructor tests. If a task isn't listed, it might not be published yet; file naming or availability may also have changed. Tutorial numbers do not necessarily identify course weeks.

## How it organizes files

```text
workspaces/dsa1/2026/X3/
  dsa-manifest.json
  exercises/              # Course interface, patched test, originals
  submission/             # Your personalized, editable Java class
  .dsa-build/             # Compiled Java classes (generated)
```

Tutorials use a similar layout; reference examples are stored under `exercises/`, and the student's `main()` is the default runnable class. For X assignments, the pipeline runs the provided instructor tests and parses *recognized* summary formats. An algorithm may fail its tests while compilation and the runner work correctly. Tutorial `main()` exit code 0 is **not evidence of algorithm correctness**. Unknown test output is reported as `UNKNOWN`, not a pass.

## CLI commands

| Command | Description |
|---|---|
| `doctor` | Check local Python, Java and optional JAR installation (offline) |
| `list` | Discover currently published assignment files |
| `setup ASSIGNMENT --user YOUR_ID --year YY` | Prepare a personalized workspace; no overwrite |
| `run ASSIGNMENT --year YY` | Compile and execute tests or tutorial `main()` |
| `status --year YY [--offline]` | Compare remote publication and local workspaces |
| `refresh [ASSIGNMENT] --year YY [--dry-run]` | Add newly published reference files only |

For extra options, run `py dsa.py COMMAND --help`. Use `--jar PATH` when your course JAR isn't in `lib/tra2017.jar`, `--root PATH` for a separate workspace, and `--arg VALUE` for tutorial `main()` arguments.

The CLI uses nonzero exit codes for configuration/download failures (`1`), explicitly incorrect X results (`2`), and Java compilation/execution failures (`3`). Exit code `0` means the command executed normally—not necessarily that a student's solution is correct.

## Run the tests

```powershell
py -m unittest discover -s tests -v
```

The current test suite includes mocked downloads, parser cases, workspace safety checks, Java compilation/integration tests, and weekly refresh scenarios. Tests requiring a JDK skip themselves if Java isn't installed. **Automated tests do not replace checking against real course files.**

## Upgrading from v0.4 without losing your work

From your **existing** project folder (`dsa-pipeline-v0.2`, even if the code inside is v0.4):

1. Keep `workspaces/` and `lib/` exactly as they are. These are intentionally absent from the ZIP.
2. Make a Git commit of your currently working v0.4 files first.
3. Extract the new release candidate ZIP into a **separate** folder.
4. Copy only `dsa.py`, the `tests/` files, and `README.md` into your existing directory. Optionally copy `.github/` and `.gitignore` for the public repository.
5. Run `py dsa.py doctor` and `py -m unittest discover -s tests -v`.

The app keeps compatibility with the previously tested v0.1 flat workspace layout for `run` and with v0.2+ split workspaces. `refresh` requires a split workspace.

## Limitations and publication notes

- Course site URL and file conventions may change. This release candidate is focused on the 2026 UEF DSA I conventions.
- Some numbered exercises require other helper Java files; standalone tutorial compilation may not handle every future publication.
- Weekly PDF discovery uses an optional legacy `dsaI_YY_deN.pdf` naming convention. Moodle-only materials cannot be retrieved with this tool.
- This CLI is **not** an autonomous monitor and does not run in the background.
- Do not publish your solutions or redistribute restricted instructor materials or the course JAR without permission. `.gitignore` excludes `workspaces/`, JARs, and generated files.
- No open-source license has been selected yet. Choose one intentionally before inviting external contributors.

## Acknowledgment

This independent student tooling project uses publicly accessible UEF course materials when explicitly requested by the person running the CLI. UEF is not responsible for the tool.
