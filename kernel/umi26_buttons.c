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
#define UMI26_QUEUE_SIZE 32u
static LCK_GRP_DECLARE(button_group, "umi26-buttons");
static LCK_MTX_DECLARE(button_lock, &button_group);
static struct hakios_touch events[UMI26_QUEUE_SIZE];
static unsigned head, count, lost;

static void
umi26_button_post(uint32_t type, uint32_t button, uint32_t x, uint32_t y)
{
    if ((type != HAKIOS_BUTTON_DOWN && type != HAKIOS_BUTTON_UP) || x || y ||
        (button != HAKIOS_BUTTON_LOCK && button != HAKIOS_BUTTON_VOLUME_UP &&
         button != HAKIOS_BUTTON_VOLUME_DOWN))
        return;
    lck_mtx_lock(&button_lock);
    if (count == UMI26_QUEUE_SIZE) {
        head = (head + 1) % UMI26_QUEUE_SIZE;
        count--;
        lost++;
    }
    events[(head + count) % UMI26_QUEUE_SIZE] = (struct hakios_touch){
        .time = mach_absolute_time(), .type = type, .finger = button
    };
    count++;
    lck_mtx_unlock(&button_lock);
}

bool
umi26_button_read(struct hakios_touch *event, unsigned *dropped)
{
    bool ready;
    lck_mtx_lock(&button_lock);
    ready = count != 0;
    if (ready) {
        *event = events[head];
        head = (head + 1) % UMI26_QUEUE_SIZE;
        count--;
    }
    *dropped = lost;
    lck_mtx_unlock(&button_lock);
    return ready;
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
