/* Exercise the driver and queue against the external SPMI v5 model. */
#include <assert.h>
#include <unistd.h>
#include "fakekernel.h"
#include "spmi_model.h"
#include "board.h"
#include <sys/board/input.h>

extern bool umi26_button_read(struct hakios_touch *, unsigned *);
extern void umi26_buttons_start(void);
static struct spmi_peripheral pon, pin;
uint32_t hakios_test_rd(vm_offset_t a) { return spmi_model_rd(a); }
void hakios_test_wr(vm_offset_t a, uint32_t v) { spmi_model_wr(a, v); }
vm_offset_t ml_io_map(vm_offset_t a, vm_size_t size) { (void)size; return a; }

static void
expect(uint32_t type, uint32_t key)
{
    struct hakios_touch e;
    unsigned lost;
    for (int i = 0; i < 400; i++) {
        if (umi26_button_read(&e, &lost)) {
            assert(!lost && e.type == type && e.finger == key && e.time && !e.x && !e.y);
            return;
        }
        usleep(5000);
    }
    assert(0 && "button event timed out");
}

static void
idle(void)
{
    struct hakios_touch e;
    unsigned lost;
    usleep(180000);
    assert(!umi26_button_read(&e, &lost) && !lost);
}

static void
cycle(struct spmi_peripheral *p, uint8_t down, uint8_t up, uint32_t key)
{
    spmi_set(p, 0x10, down);
    expect(HAKIOS_BUTTON_DOWN, key);
    idle();
    spmi_set(p, 0x10, up);
    expect(HAKIOS_BUTTON_UP, key);
}

int
main(int argc, char **argv)
{
    assert(argc == 2);
    bool bad_pin = !strcmp(argv[1], "bad-pin");
    bool off = !strcmp(argv[1], "off");
    bool other = !strcmp(argv[1], "other");
    bool touch = !strcmp(argv[1], "touch-only");
    bool invalid = !strcmp(argv[1], "invalid");
    bool active = !off && !other && !touch && !invalid;
    board = other ? "alioth" : "umi";
    boot_args = off ? "buttons=0" : touch ? "touchscreen=1" : invalid ? "buttons=2" : "buttons=1";
    const struct hakios_board *b = hakios_board();
    if (other) {
        assert(!b);
    } else {
        assert(b && b->features == HAKIOS_HAS_BUTTONS_PMIC);
        assert(b->spmi.ee == 0 && b->spmi.channels == 0);
    }
    /* Independent of the generated table, so a wrong address fails. */
    spmi.core = 0x0c440000;
    spmi.cnfg = 0x0c40a000;
    spmi.observer = 0x0e600000;
    pon.id = 0x008;
    pin.id = 0x0c5;
    spmi_channel(12, &pon, 0);
    spmi_channel(15, &pin, 0);
    pon.reg[4] = 1;
    pon.reg[5] = !strcmp(argv[1], "gen1") ? 1 : 4;
    pin.reg[4] = pin.reg[5] = 0x10;
    pin.reg[0x46] = bad_pin ? 0 : 0x80;
    pin.reg[0x10] = 1;
    umi26_buttons_start();
    idle();
    if (active) {
        spmi_set(&pon, 0x10, 0xc0); /* gen3 bits must not trigger a press */
        idle();
        cycle(&pon, 1, 0, HAKIOS_BUTTON_LOCK);
        cycle(&pon, 2, 0, HAKIOS_BUTTON_VOLUME_DOWN);
        if (bad_pin) {
            spmi_set(&pin, 0x10, 0);
            idle();
        } else {
            cycle(&pin, 0, 1, HAKIOS_BUTTON_VOLUME_UP);
        }
    }
    idle();
    pthread_mutex_lock(&spmi.lock);
    assert((spmi.transfers != 0) == active);
    assert(!spmi.writes && !spmi.denied && !spmi.elsewhere && !spmi.past_the_table);
    pthread_mutex_unlock(&spmi.lock);
    return 0;
}
