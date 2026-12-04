// Two contenders observe the Peterson guard once, with neither flag cleared.
#include <model-assert.h>
#include <stdatomic.h>
#include <stdint.h>
#include <threads.h>

#ifndef EXCHANGE_ORDER
#error Define EXCHANGE_ORDER when compiling this harness.
#endif

static atomic_int flag[2], turn;
static bool entered[2];

static void contender(void *argument)
{
    const int self = (int)(intptr_t)argument;
    const int other = 1 - self;

    atomic_store_explicit(&flag[self], 1, memory_order_release);
    atomic_exchange_explicit(&turn, other, EXCHANGE_ORDER);
    entered[self] = atomic_load_explicit(&flag[other], memory_order_acquire) == 0
                 || atomic_load_explicit(&turn, memory_order_acquire) != other;
}

int user_main(int, char **)
{
    thrd_t worker[2];
    atomic_init(&flag[0], 0);
    atomic_init(&flag[1], 0);
    atomic_init(&turn, 0);
    thrd_create(&worker[0], contender, (void *)(intptr_t)0);
    thrd_create(&worker[1], contender, (void *)(intptr_t)1);
    thrd_join(worker[0]);
    thrd_join(worker[1]);

    MODEL_ASSERT(!(entered[0] && entered[1]));
    return 0;
}
