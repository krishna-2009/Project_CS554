# Proposal coverage in the final submission

| Proposal area | Evidence in the final project |
|---|---|
| SC, TSO, RA, and SRA | Pinned SC/TSO models, custom RA/SRA encodings, baseline calibration, and full register-set comparison |
| Peterson | Bounded simultaneous-admission tests, TSO MFENCE, dummy and turn exchanges, same-location ordering controls, and an exact guard-projection argument |
| Repeated Peterson | Two attempts per worker, payload race and count checks, and a witness for four successful admissions |
| Dekker | Initial litmus doorway, full withdrawal/reassertion control flow under explicit bounds, and a successful retry witness |
| TAS and ticket locks | Bounded protected-payload checks in CDSChecker |
| RCU-style grace period | One announced reader, one update, and matched acquire/relaxed reclamation checks |
| SPSC reuse | Two messages recycled through one slot and matched acquire/relaxed recycle checks |
| Reproduction and writeup | Recorded predictions, raw witness graphs and traces, generated tables, final report, and submission archive |

The implemented scope emphasizes finite safety and precise observables. A
production RCU algorithm with dynamic readers and repeated epochs, a general
multi-slot queue, and unbounded proofs of lock safety and liveness are
separate projects. The final report distinguishes executable checks from the
analytical result for the one-round Peterson fragment.
