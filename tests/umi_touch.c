/* Run the pinned event decoder, reset and startup checks on the host. */
#include <assert.h>
#include <errno.h>
#include "fakekernel.h"

enum controller { ST, WRONG_ID, TIMEOUT, BUS_ERROR };
static enum controller chip;
static unsigned commands, polls, reset_edges, elapsed;
static bool reset_high;

static void touch_wait(unsigned ms) { elapsed += ms; }

static void touch_gpio(unsigned pin, unsigned mux, unsigned pull, unsigned drive, bool out, bool high)
{
    assert(pin == 38 && !mux && pull == 3 && drive == 3 && out);
    assert(high == (reset_edges % 2 != 0));
    reset_high = high;
    reset_edges++;
}

static int umi_fts_xfer(const uint8_t *tx, unsigned nt, uint8_t *rx, unsigned nr)
{
    assert(tx && nt);
    if (nr)
        memset(rx, 0, nr);
    if (*tx == 0x86) {
        assert(nt == 1 && nr == 8);
        if (reset_high) {
            polls++;
            if (chip != TIMEOUT)
                rx[0] = 3;
        }
    } else if (*tx == 0xfa) {
        assert(nt == 5 && nr == 4 && reset_high);
        rx[0] = chip == WRONG_ID ? 0x56 : 0x36;
        rx[1] = chip == WRONG_ID ? 0x52 : 0x39;
    } else if (*tx == 0xa6) {
        assert(nt == 3 && nr == 32);
    } else {
        assert(reset_high && !nr && (*tx == 0xa0 || *tx == 0xa2));
        commands++;
        if (chip == BUS_ERROR)
            return EIO;
    }
    return 0;
}

static void umi_touch_thread(void *arg, wait_result_t status)
{
    (void)arg;
    (void)status;
    /* Host model ends at thread dispatch. No GPIO, PMIC or I2C. */
}
#include "umi26_touch.c"

static int reset(enum controller kind)
{
    chip = kind;
    reset_high = false;
    commands = polls = reset_edges = elapsed = 0;
    return umi_fts_initialize();
}

static void send_contact(unsigned type, unsigned id, unsigned x, unsigned y)
{
    uint8_t event[8] = { type, id << 4, x, ((y & 15) << 4) | (x >> 8), y >> 4 };
    umi_fts_event(event);
}

static void expect(unsigned type, unsigned id, unsigned x, unsigned y, unsigned lost)
{
    struct hakios_touch e;
    unsigned dropped;
    assert(umi26_touch_read(&e, &dropped));
    assert(e.time && e.type == type && e.finger == id && dropped == lost);
    assert(e.x == x * 65535u / 1079 && e.y == y * 65535u / 2339);
}

static void empty(unsigned lost)
{
    struct hakios_touch e;
    unsigned dropped;
    assert(!umi26_touch_read(&e, &dropped) && dropped == lost);
}

int main(void)
{
    board = "alioth";
    boot_args = "umi_touch=1";
    umi26_touch_start();
    board = "umi";
    boot_args = "buttons=1 touchscreen=1";
    umi26_touch_start();
    boot_args = "umi_touch=2";
    umi26_touch_start();
    assert(!st.started && !fake_threads_started);
    boot_args = "umi_touch=1";
    umi26_touch_start();
    umi26_touch_start();
    assert(st.started && fake_threads_started == 1 && fake_threads_released == 1);
    puts("PASS startup gate and single dispatch");

    /* Fixed panel corners and a packed interior point independent of encoder. */
    const uint8_t down[8] = {0x13, 0x20, 0, 0, 0};
    const uint8_t move[8] = {0x23, 0x20, 0x37, 0x34, 0x92};
    const uint8_t up[8]   = {0x33, 0x20};
    umi_fts_event(down);
    umi_fts_event(down);
    umi_fts_event(move);
    umi_fts_event(move);
    umi_fts_event(up);
    umi_fts_event(up);
    expect(HAKIOS_TOUCH_DOWN, 2, 0, 0, 0);
    expect(HAKIOS_TOUCH_MOVE, 2, 1079, 2339, 0);
    expect(HAKIOS_TOUCH_UP, 2, 1079, 2339, 0);
    empty(0);
    puts("PASS corners, move, release and duplicate suppression");

    for (unsigned i = 0; i < 10; i++)
        send_contact(0x13, i, 102 * i, 231 * i);
    for (unsigned i = 0; i < 10; i++)
        expect(HAKIOS_TOUCH_DOWN, i, 102 * i, 231 * i, 0);
    send_contact(0x23, 10, 1, 1);
    send_contact(0x23, 9, 1080, 1);
    send_contact(0x23, 9, 1, 2340);
    send_contact(0xff, 3, 0, 0);
    empty(0);
    for (unsigned i = 10; i > 0; i--) {
        send_contact(0x33, i - 1, 0, 0);
        expect(HAKIOS_TOUCH_UP, i - 1, 102 * (i - 1), 231 * (i - 1), 0);
    }
    assert(st.active == 0);
    puts("PASS ten contacts, invalid packets and reverse release");

    send_contact(0x13, 1, 180, 1700);
    send_contact(0x13, 4, 200, 900);
    expect(HAKIOS_TOUCH_DOWN, 1, 180, 1700, 0);
    expect(HAKIOS_TOUCH_DOWN, 4, 200, 900, 0);
    assert(reset(TIMEOUT) == ETIMEDOUT && !commands && polls == 60 && elapsed == 130);
    expect(HAKIOS_TOUCH_UP, 1, 180, 1700, 0);
    expect(HAKIOS_TOUCH_UP, 4, 200, 900, 0);
    assert(!st.active);
    empty(0);
    puts("PASS reset releases active contacts even on timeout");
    assert(reset(WRONG_ID) == ENXIO && !commands);
    assert(reset(BUS_ERROR) == EIO && commands == 1);
    assert(reset(ST) == 0 && commands == 6 && reset_edges == 2);
    empty(0);
    puts("PASS reject wrong chip, handle I2C failure and initialize ST");

    for (unsigned i = 0; i < 40; i++)
        send_contact(i ? 0x23 : 0x13, 0, i, i);
    for (unsigned i = 8; i < 40; i++)
        expect(HAKIOS_TOUCH_MOVE, 0, i, i, 8);
    empty(8);
    send_contact(0x33, 0, 0, 0);
    expect(HAKIOS_TOUCH_UP, 0, 39, 39, 8);
    puts("PASS queue wrap, loss counter and recovery");
    return 0;
}
