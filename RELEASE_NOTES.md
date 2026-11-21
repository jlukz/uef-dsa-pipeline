# v0.4.1-rc1 — First Public Release Candidate

## Changes since v0.4

- Removed the previous hardcoded username from the CLI. Specify `--user YOUR_ID` or set `DSA_USER`.
- Default course year is the current local year, or the `DSA_YEAR` environment variable; `--year` overrides it.
- Added `doctor` for offline Java, Python, and optional course JAR checks.
- Added four release-focused CLI regression tests (35 tests total).
- Rewrote README as a self-contained fresh-install guide and kept the existing v0.1–v0.4 workspace layout compatibility.
- Added a proposed GitHub Actions test workflow for Python 3.10/3.13 on Windows, macOS, and Linux. The workflow needs to run on GitHub before platform CI can be called verified.
- Scrubbed the personal username from public documentation/test examples.

## Existing verified capabilities retained

X1–X5 instructor test runner; grouped tutorial discovery/setup/main() execution; `tra2017.jar` support; result summaries; no-overwrite safety; `status`, `refresh`, and optional weekly PDFs.

## Known limitations

Course-specific 2026 DSA I naming; not DSA II; tutorial test/reference handling varies; no automatic background monitoring; no bundled JAR; no license chosen yet. This is a **release candidate**, not a claim that every future course variant works.

## First validation

- 35 local automated tests passed on Linux/Python 3.13 with JDK 21.
- Clean ZIP extraction test passed on the same environment.
- Earlier version 0.4 passed 31 tests and the user ran `status` and `refresh` against the UEF site on Windows.
- The updated release candidate still needs to be run on the user's Windows installation.
