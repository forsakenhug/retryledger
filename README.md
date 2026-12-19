# RetryLedger

Reconcile a complete JUnit test run with partial retries. Keep untouched tests,
show which passed only after an observed failure, and never let an omitted or
skipped retry erase an earlier failure.

Requires Python 3.10+. No installation, dependencies, or network access.

## Try it

```sh
python retryledger.py --report 1 linux examples/baseline.xml --report 2 linux examples/retry.xml
```

This reports one pass, one flaky test, and one unresolved failure (exit 1). The
unchanged pass appears even though it was absent from the retry. To wire this
into CI, preserve the baseline and each retry as distinct artifacts, then run
RetryLedger once they are all available. Its JSON goes to stdout; redirect
stdout to a file if needed. Do not replace the original JUnit reports.

## Input contract

- Supply one `--report ATTEMPT SHARD XML` per report. Every shard must have an
  nonempty attempt 1 baseline; later reports may be partial. Input order does not matter.
  Retry attempt numbers may have gaps. Keep the same logical shard identifier
  even if a retry runs on another worker.
- A test identity is `(shard, classname, name)`, or
  `(shard, suite-name path, name)` if classname is missing. Parameterized
  display names must stay stable. Duplicate IDs within one report and retry IDs
  absent from the shard baseline are errors, not silently merged.
- Use UTF-8, unnamespaced JUnit XML, with one logical attempt per report. Retry
  history embedded as Maven Surefire rerun/flaky elements is rejected. This
  does not infer attempts from duplicate test cases or guess renamed tests.
  Reports larger than 32 MiB and DTDs are rejected.

## Output contract

- **passed**: latest executed attempt passed with no observed prior failure.
- **flaky**: latest executed attempt passed after an observed failure.
- **failed**: latest executed attempt failed or errored.
- **skipped**: every observed attempt skipped. A skip is recorded but does not
  supersede an earlier execution; omission adds no attempt.
- Exit **0**: no unresolved failures. **1**: at least one unresolved failure.
  **2**: bad input; no JSON result. This is a reconciliation tool, not a proof
  that all expected shard files were supplied.

Run tests with `python -m unittest discover -s tests -v`.
