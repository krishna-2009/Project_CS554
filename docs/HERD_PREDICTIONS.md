# Predictions for the final herd7 comparison

Prepared November 17, 2026, before executing the final comparison. The
check-in supplied prior evidence about the violating predicate. The final
comparison tests equality of entire outcome sets and adds a matched control.

The question is whether an acquire-release exchange supplies enough ordering
for the bounded Peterson entry fragment to match sequential consistency (SC).
The check compares the complete four-register projection
`(P0 flag1, P0 turn, P1 flag0, P1 turn)` for each variant. Both flag and turn
reads occur in each thread. This is a fixed, single-pass test with no unlock,
reset, or retry. The return values of the exchanges are deliberately excluded
from the projection because they are unused by the entry guard and the plain
version has no exchange return value.

| Test | Predicted comparison | Reason |
| --- | --- | --- |
| Plain Peterson | TSO, RA, and SRA each strictly extend the matched SC projection. | Both guards can read the other flag's initial value without the SC cycle constraint. |
| Shared dummy exchange in Peterson | RA and SRA still strictly extend the matched SC projection. TSO matches SC. | The exchange gives an ordering on the dummy location. The order of the preceding `turn` stores can disagree with that exchange order under RA and SRA. |
| Exchange on `turn` in Peterson | All four models have the exact same matched guard outcomes. This common set also matches plain Peterson under SC. | The competing turn updates now participate in the same modification order and read-from chain. The later exchange acquires from the earlier one and orders the earlier flag publication before the later flag read. |
| Shared dummy exchange in store buffering | All four models have the same two-read projection, excluding `(0,0)`. | Whichever exchange is second acquires from the first, ordering that writer's preceding store before one of the reads. |
| Separate dummy exchanges in store buffering | RA and SRA strictly extend SC by admitting `(0,0)`. TSO matches SC. | Each exchange can read its own location's initial write. They create no cross-thread read-from edge, leaving the two cross-location from-read edges outside SRA's global acyclicity check. On the x86 TSO interpretation, memory `XCHG` also orders that thread's surrounding accesses. |

For each program, SC runs the same instructions as the other models. This
controls for effects of changing the program. The Peterson variants are also
compared against the plain SC reference. `Positive` and `Negative` witness
counts can differ even where register projections are identical. All
predictions refer to the specified finite projections and do not claim that
the underlying execution graphs, full locks, or the RA/SRA and SC memory
models are equivalent.
