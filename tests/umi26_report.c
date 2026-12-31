/* Exercise the production U6 event pump with a single mock USB controller. */
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

#define EFI_ERROR(x) ((x) != 0)
enum { USB_EP_OUT = 1, USB_EP_IN = 129, UsbDeviceEventNoEvent = 0,
       UsbDeviceEventDeviceStateChange = 1, UsbDeviceEventTransferNotification = 2,
       UsbDeviceStateConnected = 0, UsbDeviceTransferStatusCompleteOK = 1 };
#ifdef UMI26_MEMORY_TEST
enum { M7_NOT_RUN = 8 };
static unsigned umi26_memory_result;
#ifdef UMI26_M12
static unsigned m12_stage;
#endif
#ifdef UMI26_M18
static unsigned m18_count;
static uint64_t m18_monitored = 304500 * 19200ULL + 1;
static struct { uint64_t first, end, irq, switches, max_late; }
    m18_stats = {500, 500 + 303410 * 19200ULL + 19199, 1205, 1854, 201234};
#elif defined(UMI26_M17)
static unsigned m17_count;
static uint64_t m17_monitored = 1190400000;
static struct { uint64_t first, end, irq, switches, max_late; }
    m17_stats = {500, 1171200500, 603, 1200, 154000};
#elif defined(UMI26_M16)
static unsigned m16_count;
#elif defined(UMI26_M15)
static unsigned m15_count;
#elif defined(UMI26_M14)
static unsigned m14_count;
#elif defined(UMI26_M13)
static unsigned m13_flags;
#endif
#ifdef UMI26_HEARTBEAT
enum { M9_COPY = 18, M9_BEATS = 5 };
static unsigned m9_beats;
#endif
#ifdef UMI26_EXCHANGE
enum { M8_READBACK = 18 };
static unsigned m8_rounds;
#endif
#else
enum { C7_OK = 1, C7_INVALID = 6, C7_QUERY_FAILED = 8 };
static struct umi26_probe { unsigned status, code; } umi26_result7 = {1, 0};
static unsigned umi26_feature0 = 1, umi26_feature7 = 2;
#endif
static uint8_t usb_rx_buf[512], usb_tx_buf[512];
static int usb_connected;
typedef union {
    uint32_t device_state;
    struct { uint32_t status; uint8_t endpoint_index; uint64_t bytes_completed; } transfer;
} usb_device_event_data;
static usb_device_event_data pending;
static unsigned msg, polls, sends, last_size, fail_send, fail_event;
static int poll_one(uint32_t *type, uint64_t *size, usb_device_event_data *data)
{
    (void)size;
    ++polls;
    *type = msg;
    *data = pending;
    msg = UsbDeviceEventNoEvent;
    return fail_event;
}
static int send_one(uint8_t ep, uint64_t len, void *buf)
{
    assert((ep == USB_EP_OUT && len == 511 && buf == usb_rx_buf) ||
           (ep == USB_EP_IN && len <= 64 && buf == usb_tx_buf));
    ++sends;
    last_size = (unsigned)len;
    return fail_send;
}
static struct controller {
    int (*send)(uint8_t, uint64_t, void *);
    int (*handle_event)(uint32_t *, uint64_t *, usb_device_event_data *);
} mock = {send_one, poll_one}, *USB = &mock;

#include "../loader/umi26_report.h"

static void link_state(unsigned state)
{
    msg = UsbDeviceEventDeviceStateChange;
    pending.device_state = state;
    umi26_report_tick();
}
static void complete(uint8_t ep, uint64_t n, uint32_t status)
{
    msg = UsbDeviceEventTransferNotification;
    pending.transfer.endpoint_index = ep;
    pending.transfer.bytes_completed = n;
    pending.transfer.status = status;
    umi26_report_tick();
}
int main(void)
{
    const char query[] = "getvar:umi26-report";
    memcpy(usb_rx_buf, query, sizeof(query));
    for (unsigned i = 0; i < 5000; ++i) umi26_report_tick();
    assert(!sends && polls == 5000);
    link_state(0);
    assert(umi26_io_state == U6_RX && sends == 1);
    complete(USB_EP_IN, 14, 1);
    assert(umi26_io_state == U6_RX && sends == 1);
#if defined(UMI26_M14) || defined(UMI26_M15) || defined(UMI26_M16) || defined(UMI26_M17) || defined(UMI26_M18)
    /* Include one out-of-range value in each dimension. The host checks
     * every response, including the rejection of contradictory tuples. */
#if defined(UMI26_M17) || defined(UMI26_M18)
#ifdef UMI26_M18
    unsigned *counter = &m18_count;
    const char header[] = "OKAYM18-", success[] = "00-6-600";
#else
    unsigned *counter = &m17_count;
    const char header[] = "OKAYM17-", success[] = "00-6-600";
#endif
    const unsigned target = 600, max_count = 601, max_status = 29, final_stage = 6;
#elif defined(UMI26_M16)
    unsigned *counter = &m16_count;
    const char header[] = "OKAYM16-", success[] = "00-6-1";
    const unsigned target = 1, max_count = 2, max_status = 27, final_stage = 6;
#elif defined(UMI26_M15)
    unsigned *counter = &m15_count;
    const char header[] = "OKAYM15-", success[] = "00-5-5";
    const unsigned target = 5, max_count = 6, max_status = 26, final_stage = 5;
#else
    unsigned *counter = &m14_count;
    const char header[] = "OKAYM14-", success[] = "00-5-1";
    const unsigned target = 1, max_count = 3, max_status = 25, final_stage = 5;
#endif
    const unsigned base_size = sizeof(header) + sizeof(success) - 2;
    for (umi26_memory_result = 0; umi26_memory_result <= max_status; ++umi26_memory_result) {
        for (m12_stage = 0; m12_stage <= final_stage + 1; ++m12_stage) {
            for (*counter = 0; *counter <= max_count; ++*counter) {
                complete(USB_EP_OUT, sizeof(query) - 1, 1);
                unsigned reply_size = base_size;
#if defined(UMI26_M17) || defined(UMI26_M18)
                if (!umi26_memory_result && m12_stage == final_stage && *counter == target) reply_size += 45;
#endif
                assert(umi26_io_state == U6_TX && last_size == reply_size);
                assert(!memcmp(usb_tx_buf, header, 8));
                int ok = !umi26_memory_result && m12_stage == final_stage && *counter == target;
                assert((!memcmp(usb_tx_buf + 8, success, sizeof(success) - 1)) == ok);
                printf("umi26-report: %.*s\n", (int)reply_size - 4, (const char *)usb_tx_buf + 4);
                complete(USB_EP_IN, reply_size, 1);
            }
        }
    }
#ifdef UMI26_M18
    /* A counter that cannot fit in the wire format must not wrap into a
     * plausible success frame, even at 600 completed rounds. */
    umi26_memory_result = 0;
    m12_stage = final_stage;
    m18_count = target;
    m18_stats.switches = (1ULL << 32) + 1200;
    complete(USB_EP_OUT, sizeof(query) - 1, 1);
    assert(last_size == 16 && !memcmp(usb_tx_buf, "OKAYM18-27-6-600", 16));
    complete(USB_EP_IN, last_size, 1);
#endif
    memcpy(usb_rx_buf, "getvar:all", 10);
    complete(USB_EP_OUT, 10, 1);
    assert(last_size == 13 && !memcmp(usb_tx_buf, "FAILread only", 13));
#elif defined(UMI26_M13)
    static const struct { unsigned status, stage, flags; const char *reply; } cases[] = {
        {8, 0, 0, "08-0-00"}, {0, 4, 0xff, "00-4-FF"}, {0, 4, 0x11, "00-4-11"},
        {16, 4, 0x3f, "16-4-3F"}, {0, 4, 0x10, "21-4-10"}, {21, 4, 1, "21-4-01"},
        {0, 2, 0x11, "08-0-00"}, {0, 4, 0x91, "08-0-00"}, {0, 4, 0x111, "08-0-00"},
        {22, 4, 0x11, "08-0-00"}, {9, 0, 0, "08-0-00"}
    };
    for (unsigned i = 0; i < sizeof(cases) / sizeof(*cases); ++i) {
        umi26_memory_result = cases[i].status;
        m12_stage = cases[i].stage;
        m13_flags = cases[i].flags;
        complete(USB_EP_OUT, sizeof(query) - 1, 1);
        assert(last_size == 15 && !memcmp(usb_tx_buf, "OKAYM13-", 8));
        assert(!memcmp(usb_tx_buf + 8, cases[i].reply, 7));
        printf("umi26-report: %.*s\n", 11, (const char *)usb_tx_buf + 4);
        complete(USB_EP_IN, 15, 1);
    }
    memcpy(usb_rx_buf, "getvar:all", 10);
    complete(USB_EP_OUT, 10, 1);
    assert(last_size == 13 && !memcmp(usb_tx_buf, "FAILread only", 13));
#elif defined(UMI26_M12)
    static const struct { unsigned status, stage; const char *reply; } cases[] = {
        {8, 0, "08-0"}, {19, 0, "19-0"}, {20, 0, "20-0"}, {14, 2, "14-2"},
        {15, 3, "15-3"}, {16, 4, "16-4"}, {0, 4, "00-4"}, {0, 3, "08-0"},
        {0, 5, "08-0"}, {9, 0, "08-0"}, {21, 0, "08-0"}
    };
    for (unsigned i = 0; i < sizeof(cases) / sizeof(*cases); ++i) {
        umi26_memory_result = cases[i].status;
        m12_stage = cases[i].stage;
        complete(USB_EP_OUT, sizeof(query) - 1, 1);
        assert(last_size == 12 && !memcmp(usb_tx_buf, "OKAYM12-", 8));
        assert(!memcmp(usb_tx_buf + 8, cases[i].reply, 4));
        printf("umi26-report: %.*s\n", 8, (const char *)usb_tx_buf + 4);
        complete(USB_EP_IN, 12, 1);
    }
    memcpy(usb_rx_buf, "getvar:all", 10);
    complete(USB_EP_OUT, 10, 1);
    assert(last_size == 13 && !memcmp(usb_tx_buf, "FAILread only", 13));
#elif defined(UMI26_HEARTBEAT)
    umi26_memory_result = 0;
    m9_beats = 5;
#ifdef UMI26_HANDOFF
#define BEAT_HEADER "OKAYM11-"
#elif defined(UMI26_MMU_TEST)
#define BEAT_HEADER "OKAYM10-"
#else
#define BEAT_HEADER "OKAYM9-"
#endif
    const unsigned len = sizeof(BEAT_HEADER "00-5") - 1;
    complete(USB_EP_OUT, sizeof(query) - 1, 1);
    assert(last_size == len && !memcmp(usb_tx_buf, BEAT_HEADER "00-5", len));
    printf("umi26-report: %.*s\n", (int)len - 4, (const char *)usb_tx_buf + 4);
    complete(USB_EP_IN, len, 1);
    umi26_memory_result = 16;
    complete(USB_EP_OUT, sizeof(query) - 1, 1);
    assert(last_size == len && !memcmp(usb_tx_buf, BEAT_HEADER "16-5", len));
    printf("umi26-report: %.*s\n", (int)len - 4, (const char *)usb_tx_buf + 4);
    complete(USB_EP_IN, len, 1);
#ifdef UMI26_HANDOFF
    umi26_memory_result = 15;
    m9_beats = 0;
    complete(USB_EP_OUT, sizeof(query) - 1, 1);
    assert(last_size == len && !memcmp(usb_tx_buf, BEAT_HEADER "15-0", len));
    complete(USB_EP_IN, len, 1);
#endif
    memcpy(usb_rx_buf, "getvar:all", 10);
    complete(USB_EP_OUT, 10, 1);
    assert(last_size == 13 && !memcmp(usb_tx_buf, "FAILread only", 13));
#elif defined(UMI26_EXCHANGE)
    umi26_memory_result = 0;
    m8_rounds = 3;
    complete(USB_EP_OUT, sizeof(query) - 1, 1);
    assert(last_size == 11 && !memcmp(usb_tx_buf, "OKAYM8-00-3", 11));
    printf("umi26-report: %.*s\n", 7, (const char *)usb_tx_buf + 4);
    complete(USB_EP_IN, 11, 1);
    umi26_memory_result = 15;
    m8_rounds = 2;
    complete(USB_EP_OUT, sizeof(query) - 1, 1);
    assert(last_size == 11 && !memcmp(usb_tx_buf, "OKAYM8-15-2", 11));
    printf("umi26-report: %.*s\n", 7, (const char *)usb_tx_buf + 4);
    complete(USB_EP_IN, 11, 1);
    memcpy(usb_rx_buf, "getvar:all", 10);
    complete(USB_EP_OUT, 10, 1);
    assert(last_size == 13 && !memcmp(usb_tx_buf, "FAILread only", 13));
#elif defined(UMI26_MEMORY_TEST)
    for (unsigned i = 0; i <= 9; ++i) {
        umi26_memory_result = i;
        complete(USB_EP_OUT, sizeof(query) - 1, 1);
        assert(umi26_io_state == U6_TX && last_size == 8);
        assert(!memcmp(usb_tx_buf, "OKAYM7-", 7) && usb_tx_buf[7] == '0' + (i > 8 ? 8 : i));
        printf("umi26-report: %.*s\n", 4, (const char *)usb_tx_buf + 4);
        complete(USB_EP_IN, 8, 1);
    }
    memcpy(usb_rx_buf, "getvar:all", 10);
    complete(USB_EP_OUT, 10, 1);
    assert(last_size == 13 && !memcmp(usb_tx_buf, "FAILread only", 13));
#else
    complete(USB_EP_OUT, sizeof(query) - 1, 1);
    assert(umi26_io_state == U6_TX && last_size == 14);
    assert(!memcmp(usb_tx_buf, "OKAYU6-100-1-2", 14));
    printf("umi26-report: %.*s\n", 10, (const char *)usb_tx_buf + 4);
    unsigned start = polls;
    for (unsigned i = 0; i < 5000; ++i) umi26_report_tick();
    assert(polls == start + 5000 && sends == 2);
    link_state(1);
    complete(USB_EP_IN, 14, 1);
    assert(umi26_io_state == U6_IDLE && !usb_connected && sends == 2);
    link_state(0);
    complete(USB_EP_OUT, 512, 1);
    complete(USB_EP_OUT, 0, 1);
    complete(USB_EP_OUT, sizeof(query) - 1, 2);
    assert(umi26_io_state == U6_RX);
    const char *invalid[] = {"getvar:all", "reboot", "download:00000001",
                             "oem run", "getvar:umi26-report-more", "getvar:umi26-repor"};
    for (unsigned i = 0; i < sizeof(invalid) / sizeof(*invalid); ++i) {
        memcpy(usb_rx_buf, invalid[i], strlen(invalid[i]));
        complete(USB_EP_OUT, strlen(invalid[i]), 1);
        assert(last_size == 13 && !memcmp(usb_tx_buf, "FAILread only", 13));
        complete(USB_EP_IN, 13, 1);
        assert(umi26_io_state == U6_RX);
    }
    memcpy(usb_rx_buf, query, sizeof(query));
    complete(USB_EP_OUT, sizeof(query), 1);
    assert(!memcmp(usb_tx_buf, "FAIL", 4));
    complete(USB_EP_IN, 13, 1);
    umi26_result7.status = 7;
    complete(USB_EP_OUT, sizeof(query) - 1, 1);
    assert(!memcmp(usb_tx_buf, "OKAYU6-700-1-X", 14));
    complete(USB_EP_IN, 14, 1);
    fail_send = 1;
    complete(USB_EP_OUT, sizeof(query) - 1, 1);
    assert(umi26_io_state == U6_IDLE);
    fail_send = 0;
    fail_event = 1;
    umi26_report_tick();
    assert(umi26_io_state == U6_IDLE);
    fail_event = 0;
    umi26_report_tick();
    assert(umi26_io_state == U6_RX);
    puts("PASS: U6 read-only USB events, stalled host, disconnect, malformed requests and recovery");
#endif
}
