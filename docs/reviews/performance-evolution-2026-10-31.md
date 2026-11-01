# Reporting and runtime performance — 2026-10-31

This review measures the reporting/runtime changes on the uncommitted
`feat/planning-and-project-evolution` branch against the archived source at
`7d09d225247f374ef90800486c6a0cd6bce5a6b5`. It is synthetic local evidence, not a
latency guarantee or a production load test. The review date follows the local
America/Sao_Paulo date; the financial cutoff used by both fixtures is
2026-11-01 in Django's configured timezone.

## Method and provenance

The extended `scripts/benchmark_reporting.py` measures 20 warm sequential
samples per operation at 0, 1,000 and 10,000 source transactions. Each size
owns a fresh process and temporary SQLite installation. The fixture spans five
years, includes up to 12 fixed schedules, and assigns approximately one tenth
of the remaining sources to six-installment credit-card purchases. It uses
one BRL account and no installation data, credentials or external provider.

The six operations are unchanged ledger synchronization, full Home, full
Analytics, its monthly HTMX island, its charts HTMX island, and an ordinary
validated daily expense POST with synchronization. The partial GETs carry
current asset and authentication-shell headers. The POST runs inside an outer
transaction rolled back after each sample; its message cookies are also
restored. This keeps the fixture fixed but excludes durable commit latency.

Each operation is warmed once. Median and nearest-rank p95 use the subsequent
20 timings. SQL statements/writes and peak Python allocation are captured in
two separate warm calls, outside timing samples. Query counts include SQL
transaction-control statements. Memory comes from `tracemalloc`, not process
RSS. Initial reconciliation and fixture setup are excluded from the warm
comparison. Both sources use the existing Python 3.12.13, Django 6.0.8 and
SQLite 3.50.4 environment with `DEBUG=True`.

The baseline is an immutable `git archive` instrumented with the extended
measurement harness, using the existing interpreter. The first incomplete
baseline attempt overlapped a browser-test run and was discarded. The completed
baseline GET/sync run had no known concurrent test workload. Its initial POST
samples were discarded because success-message cookies accumulated despite
database rollback. A first isolated repeat restored cookies but omitted the
preceding Home GET, so the baseline also recreated a missing user preference
inside every rolled-back POST. The final POST repeat restores cookies and makes
one unmeasured Home GET first, matching the full sequence's preparation. Only
that final POST repeat is used in the comparison. The final baseline JSON
records the component filenames and their harness hashes. No test runs overlap
the final measurements.

Local evidence lives in ignored
`.local/reviews/2026-10-31-evolution/`: `baseline-read-pass.json`,
`baseline-read-harness.py`, `baseline-mutation.json`, and the combined
`baseline.json`, `working.json` and `working-runtime-manifest.json`. These
files contain synthetic measurements, not financial records. All 360 working
timings completed without a failed operation: reads returned 200 and daily
POSTs returned 302. Fixture sizes, movement counts and environment fields
match the baseline. The runtime content hash before and after collection is
`ec310f2576f1c39819a3db140f42200aa14580f4e760f0a4037791bdab3caac8`.

## Results

Each cell shows **baseline → implementation**. Times are milliseconds; memory
is peak Python allocation in MiB from the separate instrumented call. Each
timing summary uses twenty serial samples. SQL includes transaction control;
writes count INSERT/UPDATE/DELETE statements.

| Sources | Operation | Median ms | p95 ms | SQL | Writes | Peak MiB |
|---:|---|---:|---:|---:|---:|---:|
| 0 | Unchanged sync | 8.8 → 6.7 | 10.7 → 7.0 | 8 → 8 | 0 → 0 | 0.07 → 0.07 |
| 0 | Home | 109.2 → 64.8 | 223.8 → 68.8 | 73 → 52 | 0 → 0 | 0.50 → 0.47 |
| 0 | Analytics | 271.2 → 133.6 | 412.2 → 153.8 | 144 → 85 | 0 → 0 | 1.07 → 1.08 |
| 0 | Monthly partial | 205.4 → 64.2 | 410.1 → 66.8 | 144 → 49 | 0 → 0 | 0.73 → 0.47 |
| 0 | Charts partial | 215.5 → 81.2 | 289.3 → 86.2 | 144 → 53 | 0 → 0 | 0.85 → 0.70 |
| 0 | Daily expense POST | 23.0 → 26.7 | 23.9 → 30.3 | 46 → 46 | 2 → 2 | 0.42 → 0.42 |
| 1,000 | Unchanged sync | 427.9 → 101.2 | 473.4 → 118.4 | 9 → 9 | 0 → 0 | 4.44 → 4.95 |
| 1,000 | Home | 453.9 → 289.8 | 988.1 → 313.9 | 75 → 54 | 0 → 0 | 6.15 → 5.78 |
| 1,000 | Analytics | 654.3 → 382.8 | 990.9 → 481.8 | 146 → 87 | 0 → 0 | 6.99 → 6.78 |
| 1,000 | Monthly partial | 1,280.0 → 278.9 | 1,466.0 → 293.4 | 146 → 51 | 0 → 0 | 6.21 → 5.89 |
| 1,000 | Charts partial | 1,253.1 → 320.5 | 1,334.4 → 334.4 | 146 → 55 | 0 → 0 | 6.50 → 6.17 |
| 1,000 | Daily expense POST | 152.3 → 130.4 | 175.8 → 166.7 | 47 → 47 | 2 → 2 | 4.60 → 5.32 |
| 10,000 | Unchanged sync | 2,898.4 → 703.3 | 3,503.4 → 732.3 | 9 → 9 | 0 → 0 | 35.35 → 37.58 |
| 10,000 | Home | 6,676.0 → 1,459.0 | 7,349.5 → 1,636.2 | 75 → 54 | 0 → 0 | 52.89 → 53.41 |
| 10,000 | Analytics | 8,183.7 → 1,772.2 | 8,464.2 → 1,856.4 | 146 → 87 | 0 → 0 | 53.76 → 53.85 |
| 10,000 | Monthly partial | 3,863.0 → 1,767.9 | 4,023.6 → 1,947.7 | 146 → 51 | 0 → 0 | 53.21 → 53.47 |
| 10,000 | Charts partial | 3,976.4 → 1,627.0 | 8,165.5 → 1,835.0 | 146 → 55 | 0 → 0 | 53.52 → 53.49 |
| 10,000 | Daily expense POST | 1,204.4 → 568.6 | 1,281.1 → 614.2 | 47 → 47 | 2 → 2 | 35.46 → 37.72 |

At 10,000 sources, median Home time fell 78.1% and full
Analytics fell 78.3%. The daily expense POST fell 52.8%,
while retaining 47 SQL statements and two writes. Warm reads and unchanged
synchronization made no persisted writes in either version.

These gains do not imply uniformly lower resource use. Full reporting still
peaked near 53 MiB. The synchronization peak rose from
35.35 to 37.58 MiB
(+6.3%). On the empty fixture, the daily expense median increased from
23.0 to 26.7 ms (+3.7 ms). These are observed tradeoffs,
not statistically established differences or capacity estimates.

## Scope and remaining costs

The implementation builds only the requested monthly or chart context for an
HTMX partial. A full Analytics response still builds both. Within a response,
`LedgerReadContext` shares owned daily balance prefixes across dated snapshots;
it is never reused after writes or across requests/users. Recurrence preflight
loads only fixed schedules and their calendar fields. Projection and capture
share the same pure target builder; persistence continues to compare actual
sources, retain confirmed settlement evidence, and write only changed derived
rows. Direct ORM changes and card-calendar changes therefore remain visible.

Asset hashing is lazy and shared only within a request; it does not introduce
a persistent stat-based cache. Non-HTML responses avoid hashing. Public pages
omit private workspace scripts, and shell transitions request a full GET so
the document receives the correct script set. The common public shell references
9 scripts (121,790 source bytes); the authenticated shell references 22
(322,174 source bytes). Thus 200,384 uncompressed bytes are excluded from the
public shell, before browser caching and transport compression. This counts
the shared head, not page-specific scripts, and does not measure loading time
or Core Web Vitals. The exact path inventory is in `script-shell.json`.

Synchronization still folds source history under its existing atomic boundary.
These changes do not implement incremental event processing, remove SQLite's
single-writer constraint, measure lock hold time, or provide concurrent-user
capacity estimates. The environment does not pin CPU frequency, and baseline
and final runs are sequential rather than interleaved; elapsed-time differences
must be interpreted with those limits. Query counts and write counts provide
an additional, less timing-sensitive comparison.

## Validation boundary

The final isolated Django run passed 1,364 tests. It retained the existing
aggregate coverage gate and measured 95.35% combined line/branch coverage.
An application-only diagnostic measured 91.21% from a separate copy of the
same data. That copy explicitly adds every application module, including
unexecuted modules, before excluding tests and migrations; the aggregate data
hash remained unchanged. A small synthetic check verified this reporting
method against an explicit-source Coverage.py run. Coverage percentages are
not substitutes for financial invariants or browser checks.

Browser validation found and corrected two shared-runtime regressions before
measurement: custom HTML fetches needed the shell header, and lazy cash-plan
capture metadata initially looked like unsaved input. The final runtime,
privacy and Analytics lot passed 40 cases. The cash-plan lot passed 10 cases
after guarding a detached form's pending preview timer; the history case also
passed three focused repetitions. The [integration review](project-evolution-2026-10-31.md)
records the remaining interface, native-fallback, security-review and tooling
scope. The benchmark ran after that validation window.
