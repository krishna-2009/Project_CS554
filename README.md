# CS 554 — Lock Algorithms Across Memory Models

Krishna Riteshkumar Patel · UIN 670178497 · Fall 2026

This project examines how weak memory ordering affects lock entry and payload
visibility. It compares SC, x86-TSO, RA, and SRA with herd7 and explores bounded
C11/C++11 programs with CDSChecker. The [final report](report/final.pdf)
includes predictions, results, an argument for the Peterson turn exchange,
and the limitations of each harness.

## Results

| Peterson entry variant | SC projections | TSO projections | RA projections | SRA projections |
|---|---:|---:|---:|---:|
| Plain stores | 7 | 12 | 12 | 12 |
| Shared dummy exchange | 7 | 7 | 9 | 9 |
| Exchange on `turn` | 7 | 7 | 7 | 7 |

Every cell includes all seven plain SC guard projections. The turn exchange
recovers that exact set under all four models. Under RA/SRA, the two additional
dummy-exchange projections both violate admission even though the both-zero
flag case is excluded. Store buffering with exchanges on separate locations
still permits both reads to return zero under RA/SRA. These are observations
about finite register projections. Herd's execution-witness counts appear in
the report and the raw runs.

The C11/C++11 control varies the order of the same `turn` exchange. Relaxed
ordering yields four dual-admission assertion failures in 18 candidates.
Acquire-release ordering yields zero in eight. This difference isolates the
reads-from synchronization that carries the earlier flag publication.

| Bounded CDSChecker case | Total | Buggy |
|---|---:|---:|
| Repeated Peterson, plain turn store | 9,592 | 1,272 |
| Repeated Peterson, acquire-release turn exchange | 17,922 | 0 |
| Dekker, release/acquire | 119 | 1 |
| Dekker, SC | 60 | 0 |
| Dekker, release/acquire plus SC entry fences | 281 | 0 |
| Fixed-reader grace period, acquire completion | 6 | 0 |
| Fixed-reader grace period, relaxed completion | 7 | 2 |
| SPSC slot reuse, acquire recycle | 22 | 0 |
| SPSC slot reuse, relaxed recycle | 25 | 4 |

The repeated case allows two attempts and two guard evaluations per attempt
per worker. Dekker includes withdrawal and retry with bounded polls. Separate
coverage runs find four successful Peterson acquisitions and a successful
Dekker withdrawal and retry. The RCU-inspired test covers one announced reader
and one update. The SPSC reuse test sends two items through one slot. These
bounds concern safety. Arbitrary repetitions, capacities, registrations,
fairness, and liveness are outside the tested scope.

## Build and reproduce

Requirements are Linux, Python 3, GNU Make, GCC/G++, Poppler `pdfinfo`, and a
LaTeX installation with TikZ, `booktabs`, `tabularx`, and `microtype`. The
bundled herd7 7.58 executable targets Linux x86-64 with glibc 2.42 or later.
The `HERD7` environment variable can select a compatible installation. See
[`docs/HERD.md`](docs/HERD.md) for the source build and
[`docs/CDSCHECKER.md`](docs/CDSCHECKER.md) for the checker compatibility patch.

```bash
make reproduce-final  # rerun the baseline and final suites and build the report
make final            # build the report from validated saved results
make final-package    # create submission/CS554_Final_Project.zip
```

The complete pipeline runs 46 baseline and 20 final herd7 cases, nine baseline
and thirteen final CDSChecker cases (including two coverage runs), eight
independent operational SC/TSO comparisons, and 32 final herd prediction
checks. The generated tables use saved JSON counters. A clean reproduction
compares the substantive results across runs without using timing or memory
addresses as evidence. The original check-in can still be built with
`make checkin`.

## Repository layout

| Directory | Contents |
|---|---|
| `models/` | Upstream SC/TSO files, custom RA/SRA encodings, and provenance |
| `litmus/` | Baseline litmus cases and final outcome comparisons |
| `cdschecker_tests/` | Bounded lock, grace-period, and SPSC harnesses |
| `scripts/` | Runners, operational reference checker, compilation, and packaging |
| `results/` | Baseline logs and summaries |
| `results/final/` | Final JSON, raw traces, coverage witnesses, and DOT graphs |
| `report/` | Final and check-in PDFs, LaTeX source, and generated tables |
| `docs/` | Proposal, predictions, analysis, tool setup, and references |
| `vendor/` | Pinned tools, models, and upstream licenses |
| `submission/` | Local final archive and upload notes |

- [Peterson turn-exchange argument](docs/PETERSON_ARGUMENT.md)
- [Herd predictions](docs/HERD_PREDICTIONS.md)
- [Lock predictions](docs/LOCK_PREDICTIONS.md)
- [Protocol predictions](docs/PROTOCOL_PREDICTIONS.md)
- [Original proposal](docs/submitted_proposal.pdf)

## AI usage

Gemini helped outline the initial plan. OpenAI Codex assisted with project
organization, documentation and report drafting, custom model and harness
implementation, debugging, and running and checking the experiments.
