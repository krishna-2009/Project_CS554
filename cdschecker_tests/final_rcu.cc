// One already-registered reader, one replacement, one grace period.
#include <librace.h>
#include <model-assert.h>
#include <stdint.h>
#include <stdatomic.h>
#include <threads.h>

static atomic_int published, reader_quiescent, coverage;
static uint32_t payload[2];
static int reader_version;
static bool reclaimed;

static void reader(void *) {
    const int version = atomic_load_explicit(&published, memory_order_acquire);
    reader_version = version;
    const uint32_t value = load_32(&payload[version]);
    MODEL_ASSERT(value == (version == 0 ? 11u : 22u));
    atomic_store_explicit(&reader_quiescent, 1, memory_order_release);
}

static void updater(void *) {
    store_32(&payload[1], 22);
    atomic_store_explicit(&published, 1, memory_order_release);
    for (int poll = 0; poll < 2; ++poll) {
        if (atomic_load_explicit(&reader_quiescent, GRACE_ORDER) == 1) {
            // Poison the old storage to model the access made by a reclaimer.
            store_32(&payload[0], 0);
            reclaimed = true;
            return;
        }
    }
}

int user_main(int, char **) {
    atomic_init(&published, 0);
    atomic_init(&reader_quiescent, 0);
    atomic_init(&coverage, 0);
    store_32(&payload[0], 11);
    store_32(&payload[1], 0);
    reader_version = -1;
    reclaimed = false;

    thrd_t reader_thread, updater_thread;
    thrd_create(&reader_thread, reader, 0);
    thrd_create(&updater_thread, updater, 0);
    thrd_join(reader_thread);
    thrd_join(updater_thread);

    // Only main touches this marker. Values 0x524341 and 0x524343
    // demonstrate old/new dereference plus reclamation, respectively.
    const int marker = 0x524340 + 2 * reader_version + reclaimed;
    atomic_store_explicit(&coverage, marker, memory_order_relaxed);
    return 0;
}
