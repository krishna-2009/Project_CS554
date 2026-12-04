# Predictions for the RCU and SPSC extensions

Recorded November 17, 2026, before the first model-checking run of these harnesses. The experiments evaluate finite safety properties under the pinned CDSChecker C11/C++11 implementation.

| Harness | Predicted result |
|---|---|
| `final_rcu_acquire` | No assertion failures or instrumented races. At least one complete trace reads the old version and performs reclamation, and at least one reads the new version and performs reclamation. |
| `final_rcu_relaxed_grace` | At least one feasible race between an old-version dereference and reclamation. The writer still checks for the reader's announcement but uses relaxed loads for that check. |
| `final_spsc_acquire` | No assertion failures or instrumented races. At least one complete trace consumes both items in order, exercising the same slot twice. |
| `final_spsc_relaxed_reuse` | At least one feasible race between the consumer's first slot read and the producer's overwrite for the second item. Only the producer's load of the recycle acknowledgement is weakened. |

## Fixed-reader RCU grace period

One reader is registered before the run and makes one read-side visit. The writer initializes the replacement object, then publishes its index with a release store. The reader acquires the index, dereferences that object, checks its value, and announces permanent quiescence with a release store. The writer polls this announcement at most twice. If it sees completion, it simulates reclaiming the old object with an instrumented write to the old payload. The old storage stays allocated throughout to permit race detection without executing an actual use after free. If both polls miss the announcement, the writer skips reclamation.

The publication edge orders initialization before any new-version dereference. The grace-period edge orders the reader's old-version access before reclamation. A relaxed completion load can read the announcement without establishing that happens-before edge. The weakened case therefore targets reclamation safety even if the checker runs the dereference first and then runs the simulated reclamation.

The harness gives a fixed, already registered reader one visit, with no arrivals during the grace period and no subsequent read-side section. It abstracts version selection to an integer and avoids reclamation on timeout. The paper's user-mode implementation additionally includes per-thread epoch counters, online/offline transitions, multiple readers, successive grace periods, and a writer lock. This experiment isolates two ordering obligations rather than implementing its Figure 10 protocol. [Lahav, Giannarakis, and Vafeiadis, POPL 2016, §5.1](https://plv.mpi-sws.org/sra/full.pdf)

## Single-slot SPSC reuse

One producer and one consumer share one reusable slot. An atomic phase encodes empty (0), first item ready (1), safe to reuse (2), second item ready (3), and second item consumed (4). Both workers poll each needed phase at most twice and return at the bound. The producer stores 11 then 22 into the same slot. The consumer asserts that each observed item matches its expected value. A release/acquire pair orders the producer's write before the consumer's read for each item. A second pair in the opposite direction orders the consumer's first read before the producer reuses the slot. The weakened variant preserves both publication pairs and removes only the recycle pair's acquire.

Both harnesses record branch outcomes in worker-private data and emit one relaxed coverage marker after joining both workers. The runner checks complete, bug-free verbose traces for the required markers. This observation happens after the operations under test.
