# Changelog

Format: [Keep a Changelog](https://keepachangelog.com/), versioning: [SemVer](https://semver.org/).
The Excel report is covered by a golden test: it does not change between versions unless noted here.

## [Unreleased]

### Fixed
- XML cross-check: median, 90% and 95% lines are compared with the formula of the Jenkins
  Performance plugin, which drops the fraction of `n * p` (JMeter rounds it). With 30 samples
  a step had p95 "wrong" by one position: a real 10-VU archive gave 34 false mismatches of 300,
  now 0. The Excel report still uses the JMeter formula and does not change.
- XML cross-check: a step whose label has `:` or `/` is found in `dashBoard_jmeter.xml`,
  where the plugin writes `_` instead (only when exactly one step matches).

- Windows: `convert.py` and `cli.py` crashed with `UnicodeEncodeError` (exit code 3) on the
  first Russian message when the output went to a pipe, a file or a CI log (the stream gets
  the ANSI code page, e.g. cp1252). Such streams are switched to UTF-8.
- TUI: an event (field change, file pick, Enter) that arrived while the app was closing raised
  `NoMatches`. All UI event handlers now ignore such late events; while the window is open
  a missing widget is still an error.
- `samples/` is checked out byte for byte on Windows (`.gitattributes`), no CRLF.
- XML cross-check: a format change of the Performance plugin is no longer silent. Unknown or
  renamed fields, unknown sections, non-numeric values and metrics missing from the whole
  file are reported as warnings ("dashBoard_jmeter.xml: нет поля <currentBuild95Line> ...").
- `dashBoard_jmeter.xml` is parsed by its tags, not by lines: a file in one line, with CRLF
  or without indentation reads the same; labels with `>` (`Login -> Home`) work.

### Changed
- TUI: when a JTL is picked, the two XML files are also looked for one and two folders above
  it (Jenkins archives keep `reports/jmeter.jtl` and the XML in `archive/`). The log says
  where each XML was found or asks to pick it in the tree.
- Faster report: the raw data sheet is written about 1.5x faster (600 000 rows: 62 s -> 44 s,
  memory unchanged at ~35 MB). The sheet is byte for byte the same (property test against
  the old writer).
- Tests run in parallel (`pytest -n auto`, pytest-xdist in requirements-dev) and the TUI
  tests wait for events instead of fixed sleeps: ~9 s instead of ~65 s. The runpy warning in
  the config test is gone.

## [2.0.1] - 2026-11-12

### Security
- SLA verdict: new `[sla]` keys `required_steps` (regexes that must each match a step in the
  run) and `min_samples`. A test that died after one request no longer passes: a missing
  required step or too few samples is FAIL.
- `compare --fail-on-regression` treats a step that vanished from the new run as a regression.
- Negative or absurd `timeStamp`/`elapsed` (and digits like `²`, 5000-digit numbers) are a
  clean input error (exit code 2), not a wrong average or a traceback. One definition of an
  integer (`jtl.is_int`/`to_int`, ASCII, up to 18 digits).
- A JTL column named like a formula (`=HYPERLINK(...)`) stays text in the raw sheet header.
- Control characters in labels (ESC sequences) are replaced in console output (SLA verdict,
  comparison, XML cross-check); labels in the TUI preview are plain text, not Rich markup.
- XML with `<!DOCTYPE`/`<!ENTITY` is refused before parsing.
- Limits: 10 000 unique labels (a label with an id inside used to take gigabytes), 16 MB per
  field (was 2 GB), 16 384 columns.
- HTML and CSV exports are written through a temporary file and `os.replace`: a symlink at
  the target is replaced, not followed.
- `openpyxl` is limited to `<3.2` (the raw sheet depends on its XML).

### Added
- `LICENSE` (MIT) and `SECURITY.md` (reporting, threat model, what lands in the report).
- `history_keep` (default 30): old copies in `history/` are pruned.
- `convert.py --strict-verify`: exit code 1 when the XML cross-check does not match.
- CI: Python 3.11, a Windows job (informational), `pip-audit` on the lock file.
- Release: `SHA256SUMS` as a separate asset and a build provenance attestation.

## [2.0.0] - 2026-11-05

### Breaking
- The Excel report no longer has the 'Сверка' sheet (it was not meant for the customer). The
  XML cross-check still runs and prints its result and the list of mismatches in the console
  and in the UI log. The other sheets are identical to before.
- Python 3.10 or newer is required (3.8 and 3.9 are dropped; the fixed-offset fallback table
  for Russian time zones is gone, named zones use the system zoneinfo database).
- Names that `convert.py` used to re-export (`ReportError`, `to_int`, `percentile`,
  `resolve_timezone`, ...) now live in their own modules (`errors`, `jtl`, `stats`,
  `timeutil`, `safety`). The deprecated aliases on `convert` are removed: import from the
  new modules.
- The 1.2.0 move into the `jmeter_reporter` package changed import paths; it should have been
  announced as breaking.

### Added
- The TUI sets the terminal window/tab title like Claude Code: the file name while choosing
  and a status while building (`[..]` building, `[ok]` done, `[!]` error or SLA failed). The
  previous title is restored on exit.
- Offline bundles are built per Python version (`jmeter-report-<ver>-offline-pyXY.zip`,
  3.10-3.13) because wheel versions differ between interpreters; `tomli` is always included.
- `samples/jmeter-5.6.3/`: a reference run from a real JMeter 5.6.3 (odd sample counts) with
  expected values produced by JMeter's own `StatCalculator` and its HTML dashboard;
  `tests/test_jmeter_reference.py` checks all numbers against it. (The dashboard computes
  p90/p95/p99 with interpolation, a different method from the Aggregate Report, so those
  are checked against `StatCalculator` only.)

### Changed
- The 'raw data' sheet is streamed straight into the .xlsx archive: 405 000 rows take about
  34 MB of memory instead of several GB. Cells look and read the same (golden test).
- The report is written to a temporary file and moved into place at the end: a failed build
  keeps the previous report, and the old version goes to `history/` only after success.
- `cli.py` returns exit code 2 for unreadable files and CSV errors (was 1 or a traceback);
  an unexpected internal error is exit code 3 with a traceback (it used to be 1, which looks
  like a failed SLA in CI). The codes are listed in `--help` and the README. `convert.py` too.
- Fields larger than 128 KB (response bodies) are read; cells over Excel's 32 767-character
  limit are cut with a counted warning.
- Temporary report files have unique names and normal permissions (two processes with the
  same `-o` do not clobber each other). The previous report is copied into `history/` before
  the new file replaces it, so the report path is never empty.
- The raw-sheet writer fails with a clear message instead of a traceback if openpyxl writes
  unexpected XML; CI runs the suite on the oldest supported openpyxl (3.0.10) as well.
- The release workflow checks SemVer: a version whose CHANGELOG section has `### Breaking`
  must raise the major number.

## [1.2.0] - 2026-11-05

### Fixed
- Median and percentiles round half UP like JMeter's `Math.round` (Python's `round` is
  banker's: on 5 or 9 samples the median was one element too low). Reports of runs with such
  sample counts change; the numbers now match JMeter.
- Formula injection: labels and response text starting with `= + - @` stay text in Excel
  and get a `'` prefix in CSV exports.
- A broken JTL no longer yields silent zeros: non-numeric `timeStamp`/`elapsed` is an error
  with a line number and a hint about `timestamp_format`; a cut-off last line is skipped with
  a warning; a bad line in the middle is an error.
- Encoding: no more silent replacement characters; non-UTF-8 files give a clear error,
  `JTL_ENCODING=cp1251` reads them.
- SLA with `error_pct` on a JTL without the `success` column is refused instead of failing.
- HTML summary shows the exact error count instead of one recomputed from a percentage.

### Changed
- Code moved into the `jmeter_reporter` package (`python convert.py` etc. work as before;
  `pip install .` now provides `jmeter-report`, `jmeter-report-cli`, `jmeter-report-tui`).
- One statistics engine (`stats.py`) for the report, SLA, comparison and exports; it keeps a
  histogram per label instead of every sample (memory depends on distinct values, not rows).
  The raw-data pass streams the file instead of holding a list of rows.
- `convert.py` returns exit code 2 on input errors (like `cli.py`); library code no longer
  calls `sys.exit`.
- Comparison ignores noise: `min_abs_delta_ms` (default 10) and `min_samples` (default 5).
- Docker image: runs as a non-root user (use `--user "$(id -u):$(id -g)"`), base image pinned
  by digest, dependencies installed from `requirements.lock` with hashes.
- CI: actions pinned by SHA, read-only token, Python 3.9/3.12/3.13 plus a core-only 3.8 job,
  coverage gate 90%, Dependabot.

### Added
- Property-based tests (hypothesis) for the formulas; tests for malformed JTL files.

## [1.1.0] - 2026-11-05

### Added
- Run history: a report that is about to be overwritten moves to `history/` with its own
  timestamp, every run is appended to `history/journal.jsonl`. TUI: Ctrl+J shows recent runs.
  `keep_history = false` in `report.toml` turns it off.

## [1.0.0] - 2026-11-05

### Added
- Textual TUI: file tree, preview, options, Ctrl+key shortcuts.
- Cross-check of the JTL against the Jenkins XML files (standardResults, dashBoard).
- `cli.py check` - SLA verdict from `report.toml` with exit codes 0/1/2.
- `cli.py compare` - comparison of two runs (xlsx, CSV fallback).
- `cli.py export` - standalone HTML and CSV summaries.
- `report.toml` configuration (`[report]`, `[compare]`, `[export]`, `[sla]`).
- `--no-raw-data` / `include_raw_data = false` - skip the raw-data sheet for huge runs.
- Docker image, `docker-compose.yml`, `report.sh`.
- Isolated-contour mode: stdlib-only commands, `minitoml.py`, offline bundle
  (`tools/make_offline_bundle.py`), Python 3.8 support for the core, `docs/OFFLINE.md`.
- Dependencies split: `requirements.txt` (core), `requirements-tui.txt`, `requirements-dev.txt`.

### Changed
- Streaming statistics for comparison and checks (about 10x less memory on 400k rows).
