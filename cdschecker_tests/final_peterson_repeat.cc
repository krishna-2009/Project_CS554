// Two attempts per worker, each with at most two observations of the guard.
// Abandoning an attempt clears its flag and allows the next attempt to start.
#include <librace.h>
#include <model-assert.h>
#include <stdatomic.h>
#include <stdint.h>
#include <threads.h>

#ifndef USE_TURN_EXCHANGE
#error Define USE_TURN_EXCHANGE when compiling this harness.
#endif

static constexpr int attempts = 2;
static constexpr int guard_budget = 2;
static atomic_int flag[2], turn;
static uint32_t count;
static unsigned successful[2];

static bool try_peterson(int self)
{
    const int other = 1 - self;
    atomic_store_explicit(&flag[self], 1, memory_order_release);
#if USE_TURN_EXCHANGE
    atomic_exchange_explicit(&turn, other, memory_order_acq_rel);
#else
    atomic_store_explicit(&turn, other, memory_order_release);
#endif

    for (int poll = 0; poll < guard_budget; ++poll) {
        if (atomic_load_explicit(&flag[other], memory_order_acquire) == 0
            || atomic_load_explicit(&turn, memory_order_acquire) != other)
            return true;
    }
    atomic_store_explicit(&flag[self], 0, memory_order_release);
    return false;
}

static void contender(void *argument)
{
    const int self = (int)(intptr_t)argument;
    unsigned admitted = 0;

    for (int attempt = 0; attempt < attempts; ++attempt) {
        if (try_peterson(self)) {
            store_32(&count, load_32(&count) + 1);
            ++admitted;
            atomic_store_explicit(&flag[self], 0, memory_order_release);
        }
    }
    successful[self] = admitted;
}

int user_main(int, char **)
{
    thrd_t worker[2];
    atomic_init(&flag[0], 0);
    atomic_init(&flag[1], 0);
    atomic_init(&turn, 0);
    store_32(&count, 0);
    thrd_create(&worker[0], contender, (void *)(intptr_t)0);
    thrd_create(&worker[1], contender, (void *)(intptr_t)1);
    thrd_join(worker[0]);
    thrd_join(worker[1]);

    MODEL_ASSERT(load_32(&count) == successful[0] + successful[1]);
#if COVER_PROGRESS
    // A feasible failure of this dedicated assertion witnesses four admissions.
    MODEL_ASSERT(successful[0] + successful[1] < 2 * attempts); // progress target
#endif
    return 0;
}
