# Predictions before running the final lock harnesses

These predictions specify which outcomes to look for before executing the new CDSChecker tests. Each verdict concerns the finite test program under the pinned checker’s C11/C++11 model.

## Peterson turn exchange

Both one-pass variants use release flag stores, acquire flag loads, and an acquire turn load when the other flag is observed set. Their only difference is the order on the exchange of the turn variable. The harness asserts, after joining both threads, that both threads did not pass their guards. It performs no unlock.

- **Relaxed exchange.** Predict a joint-admission witness. The exchanges still share a total modification order and the later exchange reads the preceding exchange. With relaxed ordering that read creates no synchronizes-with edge. Both acquire flag reads can therefore read the respective initial zeros.
- **Acquire-release exchange.** Predict no joint-admission witness. The later exchange acquires the earlier exchange. The earlier thread's flag store then happens before the later thread's flag read, so that read must see the flag set. The later exchange wrote its own yielding turn value. It cannot read past its own exchange to see the earlier turn value, so its guard prevents entry.

## Repeated Peterson acquisitions

Each thread makes two attempts. Each attempt reads the guard at most twice and clears its flag if it exhausts the budget. An admitted attempt increments a common payload using the checker's non-atomic read and write instrumentation and then releases the flag. Main checks the final payload against the two thread-local admission counts after join.

- **Release and acquire with a plain turn store.** Predict a payload race. A release store and acquire loads alone allow both threads to pass their first guards when both flag reads observe initialization. Unordered payload increments then conflict.
- **Acquire-release exchange on turn.** Predict zero reported payload races and zero count assertion failures. Consecutive turn exchanges connect contenders. When a thread enters based on the opposing release of its flag, the acquire flag read publishes the previous owner's payload. If admission instead depends on a newer turn exchange, the acquire turn read can carry publication from the other thread's preceding unlock. The harness uses both acquire reads and short-circuits the turn load when the flag is clear.
- **Progress witness.** Predict a feasible execution in which both workers complete both attempts under the acquire-release exchange. The two-attempt scenario has a sequential schedule. Finding that schedule tests that the bounded workload exercises repeated successful entry.

## Dekker

Each worker attempts entry once. The program raises its flag, checks the opposing flag, consults the turn in a conflict, withdraws when turning over priority, waits within a finite budget, raises its flag again after the turn changes, and retries. Admission increments the same instrumented payload, passes the turn, and clears the flag. Bound exhaustion clears the worker's flag without changing the turn. Main checks the payload count after joining both threads.

- **All sequentially consistent.** Predict zero races and zero count assertion failures. For both initially contending threads to observe their opposing flags clear without withdrawal, the two flag reads and two flag stores would need to form a cycle in the SC order. When a flag is withdrawn, the thread waits for the other thread to pass the turn before retrying.
- **Release stores and acquire loads.** Predict a payload race. Both initial opposing-flag loads may return zero without acquiring the opposing release, and both threads can access the payload.
- **SC entry/reassertion fence with acquire/release operations.** Predict that paired SC fences suppress the simultaneous initial-clear path. Also test whether the two-thread bounded implementation preserves payload synchronization after withdrawal and retry. The full harness has more possible paths than the initial flag test. The results will determine whether additional ordering is needed.
- **Retry witness.** Predict an SC execution in which a worker withdraws, observes the turn change, reasserts its flag and succeeds, and both workers enter. This is a nonvacuity check on the retry path.
