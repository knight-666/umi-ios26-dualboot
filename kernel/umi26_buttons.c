/* PM8150 diagnostic. Called once in BSD startup before launching userspace. */
#undef PEXPERT_KERNEL_PRIVATE
#include <kern/locks.h>
#include <kern/clock.h>
#include <libkern/libkern.h>
#include <sys/board/input.h>
#include "board.h"

bool
hakios_board_has(uint64_t feature)
{
    const struct hakios_board *b = hakios_board();
    return b && (b->features & feature) != 0;
}

/* Preserve the input record ABI, without pulling in alioth display,
 * GPU power management or user-space input injection. */
#define UMI26_QUEUE_NAME "umi26-buttons"
#include "umi26_input_queue.h"

static void
umi26_button_post(uint32_t type, uint32_t button, uint32_t x, uint32_t y)
{
    if ((type != HAKIOS_BUTTON_DOWN && type != HAKIOS_BUTTON_UP) || x || y ||
        (button != HAKIOS_BUTTON_LOCK && button != HAKIOS_BUTTON_VOLUME_UP &&
         button != HAKIOS_BUTTON_VOLUME_DOWN))
        return;
    umi26_enqueue(type, button, x, y);
}

bool
umi26_button_read(struct hakios_touch *event, unsigned *dropped)
{
    return umi26_dequeue(event, dropped);
}

/* Use the native kernel printf and keep the callback local to this driver. */
#undef printf
#define hakios_touch_post umi26_button_post
#include "buttons.c"

void
umi26_buttons_start(void)
{
    uint32_t enabled = 0;
    if (PE_parse_boot_argn("buttons", &enabled, sizeof(enabled)) && enabled == 1 &&
        hakios_board_has(HAKIOS_HAS_BUTTONS_PMIC))
        hakios_buttons_init();
}
