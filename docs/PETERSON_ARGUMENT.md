# Why an exchange on `turn` works in the two-thread entry fragment

## Claim and assumptions

Each thread `i` sets `flag[i]=1`, exchanges `1-i` into `turn`, and reads the
other flag and `turn`, in that order. Both reads are unconditional in this
fragment. The test starts with both flags clear and has exactly one exchange
per worker and no unlock. The memory model has per-location modification
order, update atomicity, and release/acquire synchronization. For equality,
the model also admits the SC schedules exhibited below. Stores to the
flags release, the exchanges acquire and release, and the guard loads acquire.

The full observed guard-outcome set of this fragment coincides with SC under
these assumptions. At most one thread's guard permits entry. The claim is
about the four guard registers of this fragment. The repeated-acquisition and
payload tests separately exercise unlock, retry, and data publication.

## Proof

Let A be the worker whose exchange comes first in the modification order of
`turn`, and B the worker whose exchange comes second. Update atomicity means
that B's exchange reads the modification immediately before it, namely A's
exchange. The acquire half of B synchronizes with the release half of A. By
thread order and transitivity, A's `flag[A]=1` happens before B's flag load.
Write–read coherence forces B to see `1`, because the only earlier flag value
is its initial `0` and this fragment has no flag clear.

B's exchange also happens before B's `turn` load. Write–read coherence
requires B to read its own exchange or a later modification. Its exchange is
last, so it sees the value it wrote: the identity of A. B's guard thus waits.
A's guard readings are the only free pair. A's flag load can see `0` or `1`,
and A's `turn` load can see A's or B's exchange. This gives at most four
projections for each choice of B.

All four pairs for A are realizable under SC. For `(flag,turn)` observations
`(0,A's value)`, place both A loads before B raises its flag. For
`(0,B's value)`, place B's flag store and exchange between A's loads. For
`(1,A's value)`, place B's flag store before A's flag load and B's exchange
after A's `turn` load. For `(1,B's value)`, place B's flag store and exchange
before A's flag load. In each construction, A's exchange remains first and
B's loads can run after B's exchange. The symmetric choice of B adds three
new states since both choices can produce both waiting guards. Total: seven
register projections. The identity of the second exchanger is not itself an
observed guard register.

## What the argument depends on

A relaxed exchange still reads the immediately preceding modification of
`turn`. The proof also needs the synchronization edge transmitting the earlier
flag store. With relaxed exchanges, both workers can read initial flags and
permit entry even though their exchanges are ordered on `turn`.

A shared dummy exchange carries a synchronization edge, but its order need
not match the modification order of the plain `turn` stores. The witness in
[formal_scope.md](formal_scope.md) gives a concrete disagreement. Separate dummy
locations permit a different failure: their exchanges need not read from each
other at all. These comparisons identify the role of both the location and the
ordering mode.

The C++ atomic-order rule is stated in the
[working draft's atomic ordering section](https://eel.is/c++draft/atomics.order).
The formal `.cat` tests interpret exchanges as acq_rel updates in the model of
[Lahav, Giannarakis, and Vafeiadis](https://plv.mpi-sws.org/sra/full.pdf).
