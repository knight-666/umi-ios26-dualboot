/* One independent kernel-only FIFO per input driver. */
#ifndef UMI26_INPUT_QUEUE_H
#define UMI26_INPUT_QUEUE_H
#include <kern/clock.h>
#include <kern/locks.h>
#include <sys/board/input.h>

#define UMI26_QUEUE_SIZE 32u
static LCK_GRP_DECLARE(input_group, UMI26_QUEUE_NAME);
static LCK_MTX_DECLARE(input_lock, &input_group);
static struct hakios_touch records[UMI26_QUEUE_SIZE];
static unsigned first_record, record_count, lost_records;

static void
umi26_enqueue(uint32_t type, uint32_t id, uint32_t x, uint32_t y)
{
    lck_mtx_lock(&input_lock);
    if (record_count == UMI26_QUEUE_SIZE) {
        first_record = (first_record + 1) % UMI26_QUEUE_SIZE;
        record_count--;
        lost_records++;
    }
    records[(first_record + record_count) % UMI26_QUEUE_SIZE] = (struct hakios_touch){
        .time = mach_absolute_time(), .type = type, .finger = id, .x = x, .y = y
    };
    record_count++;
    lck_mtx_unlock(&input_lock);
}

static bool
umi26_dequeue(struct hakios_touch *event, unsigned *dropped)
{
    lck_mtx_lock(&input_lock);
    bool ready = record_count != 0;
    if (ready) {
        *event = records[first_record];
        first_record = (first_record + 1) % UMI26_QUEUE_SIZE;
        record_count--;
    }
    *dropped = lost_records;
    lck_mtx_unlock(&input_lock);
    return ready;
}
#endif
