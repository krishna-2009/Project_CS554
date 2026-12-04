// One reusable slot, two publications, one producer and one consumer.
#include <librace.h>
#include <model-assert.h>
#include <stdint.h>
#include <stdatomic.h>
#include <threads.h>

static atomic_int phase, coverage;
static uint32_t slot;
static int produced, consumed;

static bool await_phase(int desired, memory_order order) {
    for (int poll = 0; poll < 2; ++poll) {
        if (atomic_load_explicit(&phase, order) == desired)
            return true;
    }
    return false;
}

static void producer(void *) {
    store_32(&slot, 11);
    atomic_store_explicit(&phase, 1, memory_order_release);
    produced = 1;
    if (await_phase(2, REUSE_ORDER)) {
        store_32(&slot, 22);
        atomic_store_explicit(&phase, 3, memory_order_release);
        produced = 2;
    }
}

static void consumer(void *) {
    for (int item = 0; item < 2; ++item) {
        const int ready = 2 * item + 1;
        if (!await_phase(ready, memory_order_acquire))
            return;
        MODEL_ASSERT(load_32(&slot) == (item == 0 ? 11u : 22u));
        atomic_store_explicit(&phase, ready + 1, memory_order_release);
        consumed = item + 1;
    }
}

int user_main(int, char **) {
    atomic_init(&phase, 0);
    atomic_init(&coverage, 0);
    store_32(&slot, 0);
    produced = consumed = 0;

    thrd_t producer_thread, consumer_thread;
    thrd_create(&producer_thread, producer, 0);
    thrd_create(&consumer_thread, consumer, 0);
    thrd_join(producer_thread);
    thrd_join(consumer_thread);

    // The complete two-item path writes 0x53504a to this main-only marker.
    const int marker = 0x535040 + 4 * produced + consumed;
    atomic_store_explicit(&coverage, marker, memory_order_relaxed);
    return 0;
}
