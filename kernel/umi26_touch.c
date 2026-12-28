/* Standalone UMI ST touch input. Hardware startup is opt-in and separate
 * from the button driver. Neither queue is a user-space HID endpoint. */
#undef PEXPERT_KERNEL_PRIVATE
#include <libkern/libkern.h>
#include "board.h"
#define UMI26_QUEUE_NAME "umi26-touch"
#include "umi26_input_queue.h"

static void
umi26_touch_post(uint32_t type, uint32_t id, uint32_t x, uint32_t y)
{
    if ((type == HAKIOS_TOUCH_DOWN || type == HAKIOS_TOUCH_MOVE ||
         type == HAKIOS_TOUCH_UP) && id < 10 && x <= 65535 && y <= 65535)
        umi26_enqueue(type, id, x, y);
}

bool
umi26_touch_read(struct hakios_touch *event, unsigned *dropped)
{
    return umi26_dequeue(event, dropped);
}

#define hakios_touch_post umi26_touch_post
#include "umi_touch.c"

void
umi26_touch_start(void)
{
    if (hakios_board() != NULL)
        umi_touch_init();
}
