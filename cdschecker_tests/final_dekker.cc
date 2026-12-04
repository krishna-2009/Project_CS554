// One acquisition attempt per worker with the complete Dekker control flow.
// A bounded attempt may abort when its flag or turn observation budget runs out.
#include <librace.h>
#include <model-assert.h>
#include <stdatomic.h>
#include <stdint.h>
#include <threads.h>

#if !defined(STORE_ORDER) || !defined(LOAD_ORDER)
#error Define STORE_ORDER and LOAD_ORDER when compiling this harness.
#endif

static constexpr int flag_budget = 3;
static constexpr int turn_wait_budget = 3;
static atomic_int flag[2], turn;
static uint32_t count;
static bool admitted[2], entered_after_retry[2];

static void raise_flag(int self)
{
    atomic_store_explicit(&flag[self], 1, STORE_ORDER);
#if ENTRY_FENCE
    atomic_thread_fence(memory_order_seq_cst);
#endif
}

static bool try_dekker(int self, bool &retried)
{
    const int other = 1 - self;
    int remaining_turn_wait_loads = turn_wait_budget;

    raise_flag(self);
    for (int poll = 0; poll < flag_budget; ++poll) {
        if (atomic_load_explicit(&flag[other], LOAD_ORDER) == 0)
            return true;
        if (atomic_load_explicit(&turn, LOAD_ORDER) == self)
            continue;

        atomic_store_explicit(&flag[self], 0, STORE_ORDER);
        bool my_turn = false;
        while (remaining_turn_wait_loads > 0) {
            --remaining_turn_wait_loads;
            if (atomic_load_explicit(&turn, LOAD_ORDER) == self) {
                my_turn = true;
                break;
            }
        }
        if (!my_turn)
            return false;
        raise_flag(self);
        retried = true;
    }
    atomic_store_explicit(&flag[self], 0, STORE_ORDER);
    return false;
}

static void contender(void *argument)
{
    const int self = (int)(intptr_t)argument;
    bool retried = false;
    admitted[self] = try_dekker(self, retried);
    entered_after_retry[self] = admitted[self] && retried;

    if (admitted[self]) {
        store_32(&count, load_32(&count) + 1);
        atomic_store_explicit(&turn, 1 - self, STORE_ORDER);
        atomic_store_explicit(&flag[self], 0, STORE_ORDER);
    }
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

    MODEL_ASSERT(load_32(&count) == (uint32_t)(admitted[0] + admitted[1]));
#if COVER_PROGRESS
    // Both workers entered, and at least one entered after withdrawal and retry.
    const bool both_entered_after_retry =
        admitted[0] && admitted[1] && (entered_after_retry[0] || entered_after_retry[1]);
    MODEL_ASSERT(!both_entered_after_retry); // progress target
#endif
    return 0;
}
