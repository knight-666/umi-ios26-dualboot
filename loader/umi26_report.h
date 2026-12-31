/* U6: one read-only fastboot variable. Never dispatch to the command server.
 * One event per tick. An outstanding transfer cannot hold up the menu timer. */
#ifndef UMI26_REPORT_H
#define UMI26_REPORT_H
#if defined(UMI26_M13) && !defined(UMI26_M12)
#error "M13 requires the M12 stage monitor"
#endif
#if defined(UMI26_M14) && (!defined(UMI26_M12) || defined(UMI26_M13))
#error "M14 requires the M12 stage monitor without the M13 sampler"
#endif
#if defined(UMI26_M15) && (!defined(UMI26_M12) || defined(UMI26_M13) || defined(UMI26_M14))
#error "M15 requires its own M12 stage monitor profile"
#endif
#if defined(UMI26_M16) && (!defined(UMI26_M12) || defined(UMI26_M13) || defined(UMI26_M14) || defined(UMI26_M15))
#error "M16 requires its own M12 stage monitor profile"
#endif
#if defined(UMI26_M17) && (!defined(UMI26_M12) || defined(UMI26_M13) || \
    defined(UMI26_M14) || defined(UMI26_M15) || defined(UMI26_M16))
#error "M17 requires its own M12 stage monitor profile"
#endif
#if defined(UMI26_M18) && (!defined(UMI26_M12) || defined(UMI26_M13) || \
    defined(UMI26_M14) || defined(UMI26_M15) || defined(UMI26_M16) || defined(UMI26_M17))
#error "M18 requires its own M12 stage monitor profile"
#endif
#if defined(UMI26_M12) && (!defined(UMI26_MEMORY_TEST) || !defined(UMI26_USB_REPORT) || \
    defined(UMI26_HEARTBEAT) || defined(UMI26_MMU_TEST) || defined(UMI26_HANDOFF) || \
    defined(UMI26_EXCHANGE) || defined(UMI26_CORE7) || defined(UMI26_QEMU_PROGRESS))
#error "M12 requires its own read-only memory report profile"
#endif
enum umi26_io { U6_IDLE, U6_RX, U6_TX };
static enum umi26_io umi26_io_state;

#ifdef UMI26_MEMORY_TEST
static unsigned umi26_answer(const uint8_t *request, uint64_t length, uint8_t *out)
{
    static const char query[] = "getvar:umi26-report";
    static const char unsupported[] = "FAILread only";
#ifdef UMI26_M18
    static const char reply[] = "OKAYM18-08-0-000";
#elif defined(UMI26_M17)
    static const char reply[] = "OKAYM17-08-0-000";
#elif defined(UMI26_M16)
    static const char reply[] = "OKAYM16-08-0-0";
#elif defined(UMI26_M15)
    static const char reply[] = "OKAYM15-08-0-0";
#elif defined(UMI26_M14)
    static const char reply[] = "OKAYM14-08-0-0";
#elif defined(UMI26_M13)
    static const char reply[] = "OKAYM13-08-0-00";
    static const char hex[] = "0123456789ABCDEF";
#elif defined(UMI26_M12)
    static const char reply[] = "OKAYM12-08-0";
#elif defined(UMI26_HANDOFF)
    static const char reply[] = "OKAYM11-08-0";
#elif defined(UMI26_MMU_TEST)
    static const char reply[] = "OKAYM10-08-0";
#elif defined(UMI26_HEARTBEAT)
    static const char reply[] = "OKAYM9-08-0";
#elif defined(UMI26_EXCHANGE)
    static const char reply[] = "OKAYM8-08-0";
#else
    static const char reply[] = "OKAYM7-8";
#endif
    if (length != sizeof(query) - 1 || memcmp(request, query, sizeof(query) - 1)) {
        memcpy(out, unsupported, sizeof(unsupported) - 1);
        return sizeof(unsupported) - 1;
    }
    memcpy(out, reply, sizeof(reply) - 1);
#if defined(UMI26_M14) || defined(UMI26_M15) || defined(UMI26_M16) || defined(UMI26_M17) || defined(UMI26_M18)
    /* Invalid tuples keep the not-run response. M15 counts only the
     * verified prefix. Saturating this field could create false success. */
    unsigned status = umi26_memory_result, stage = m12_stage;
#if defined(UMI26_M17) || defined(UMI26_M18)
#ifdef UMI26_M18
    unsigned count = m18_count;
#else
    unsigned count = m17_count;
#endif
    unsigned target = 600, maximum = 600, final_stage = 6;
    int trial_error = stage == 6 && (status == 27 ||
                      ((status == 26 || status == 28) && count < target));
#elif defined(UMI26_M16)
    unsigned count = m16_count;
    unsigned target = 1, maximum = 1, final_stage = 6;
    int trial_error = status == 26 && stage == 6 && !count;
#elif defined(UMI26_M15)
    unsigned count = m15_count;
    unsigned target = 5, maximum = 5, final_stage = 5;
    int trial_error = status == 25 && stage == 5;
#else
    unsigned count = m14_count > 2 ? 2 : m14_count;
    unsigned target = 1, maximum = 2, final_stage = 5;
    int trial_error = 0;
#endif
    if (stage <= final_stage && count <= maximum && (!count || stage == final_stage) &&
        ((!status && stage == final_stage && count == target) || trial_error ||
         (!stage && ((status >= 1 && status <= 8) || (status >= 10 && status <= 20))) ||
         status == 6 || status == 7 || (status >= 14 && status <= 18) ||
         (status == 22 && stage == 4) ||
#if !defined(UMI26_M16) && !defined(UMI26_M17) && !defined(UMI26_M18)
         (status == 23 && stage == 5) ||
#endif
         (status == 24 && stage >= 4))) {
        out[8] = '0' + status / 10;
        out[9] = '0' + status % 10;
        out[11] = '0' + stage;
#if defined(UMI26_M17) || defined(UMI26_M18)
        out[13] = '0' + count / 100;
        out[14] = '0' + count / 10 % 10;
        out[15] = '0' + count % 10;
        /* Only include aggregate timing and count data for a complete run.
         * One Fastboot reply, no device addresses or command inputs. */
        if (!status) {
            static const char digits[] = "0123456789ABCDEF";
#ifdef UMI26_M18
            /* Five minutes at 19.2 MHz exceeds 32 bits. Only the elapsed
             * times use whole milliseconds. Keep peak lateness in ticks. */
            uint64_t values[5] = {(m18_stats.end - m18_stats.first) / 19200ULL,
                                  m18_monitored / 19200ULL, m18_stats.irq,
                                  m18_stats.switches, m18_stats.max_late};
#else
            uint64_t values[5] = {m17_stats.end - m17_stats.first, m17_monitored,
                                  m17_stats.irq, m17_stats.switches, m17_stats.max_late};
#endif
            unsigned pos = sizeof(reply) - 1;
            _Static_assert(sizeof(reply) - 1 + 5 * 9 <= 64, "Fastboot response limit");
            for (unsigned i = 0; i < 5; ++i) {
                if (values[i] > 0xffffffffULL) {
                    out[8] = '2'; out[9] = '7';
                    return sizeof(reply) - 1;
                }
                out[pos++] = '-';
                for (unsigned n = 8; n; --n)
                    out[pos++] = digits[(values[i] >> (4 * (n - 1))) & 15];
            }
            return pos;
        }
#else
        out[13] = '0' + count;
#endif
    }
#elif defined(UMI26_M13)
    /* The timer condition bit is defined only for an enabled timer. */
    unsigned flags = m13_flags, status = umi26_memory_result;
    if (status <= 21 && status != 9 && m12_stage <= 4 && (status || m12_stage == 4) &&
        flags <= 0xff && (!(flags & 0x80) || (flags & 0x20))) {
        if (!status && (flags & 0x11) != 0x11) status = 21;
        out[8] = '0' + status / 10;
        out[9] = '0' + status % 10;
        out[11] = '0' + m12_stage;
        out[13] = hex[flags >> 4];
        out[14] = hex[flags & 15];
    }
#elif defined(UMI26_M12)
    if (umi26_memory_result <= 20 && umi26_memory_result != 9 && m12_stage <= 4 &&
        (umi26_memory_result || m12_stage == 4)) {
        out[sizeof(reply) - 5] = '0' + umi26_memory_result / 10;
        out[sizeof(reply) - 4] = '0' + umi26_memory_result % 10;
        out[sizeof(reply) - 2] = '0' + m12_stage;
    }
#elif defined(UMI26_HEARTBEAT)
    if (umi26_memory_result <= M9_COPY && m9_beats <= M9_BEATS) {
        out[sizeof(reply) - 5] = '0' + umi26_memory_result / 10;
        out[sizeof(reply) - 4] = '0' + umi26_memory_result % 10;
        out[sizeof(reply) - 2] = '0' + m9_beats;
    }
#elif defined(UMI26_EXCHANGE)
    if (umi26_memory_result <= M8_READBACK && m8_rounds <= 3) {
        out[7] = '0' + umi26_memory_result / 10;
        out[8] = '0' + umi26_memory_result % 10;
        out[10] = '0' + m8_rounds;
    }
#else
    if (umi26_memory_result <= M7_NOT_RUN) out[7] = '0' + umi26_memory_result;
#endif
    return sizeof(reply) - 1;
}
#elif defined(UMI26_QEMU_PROGRESS)
#include "umi26_progress.h"
#else
static uint8_t umi26_report_digit(unsigned flags)
{
    return flags < 4 ? (uint8_t)('0' + flags) : 'X';
}

static unsigned umi26_answer(const uint8_t *request, uint64_t length, uint8_t *out)
{
    static const char query[] = "getvar:umi26-report";
    static const char unsupported[] = "FAILread only";
    static const char reply[] = "OKAYU6-000-X-X";
    if (length != sizeof(query) - 1 || memcmp(request, query, sizeof(query) - 1)) {
        memcpy(out, unsupported, sizeof(unsupported) - 1);
        return sizeof(unsupported) - 1;
    }
    const struct umi26_probe *r = &umi26_result7;
    unsigned status = r->status <= C7_QUERY_FAILED ? r->status : C7_INVALID;
    unsigned detail = r->code < 100 ? r->code : 99;
    memcpy(out, reply, sizeof(reply) - 1);
    out[7] = '0' + status;
    out[8] = '0' + detail / 10;
    out[9] = '0' + detail % 10;
    out[11] = umi26_report_digit(umi26_feature0);
    if (status == C7_OK) out[13] = umi26_report_digit(umi26_feature7);
    return sizeof(reply) - 1;
}
#endif

static void umi26_report_tick(void)
{
    uint32_t msg = UsbDeviceEventNoEvent;
    uint64_t size = 0;
    usb_device_event_data event = {0};
    if (EFI_ERROR(USB->handle_event(&msg, &size, &event))) return;
    if (msg == UsbDeviceEventDeviceStateChange) {
        usb_connected = event.device_state == UsbDeviceStateConnected;
        umi26_io_state = U6_IDLE;
    } else if (msg == UsbDeviceEventTransferNotification) {
        uint8_t ep = event.transfer.endpoint_index;
        if (umi26_io_state == U6_IDLE || ep != (umi26_io_state == U6_RX ? USB_EP_OUT : USB_EP_IN))
            return;
        umi26_io_state = U6_IDLE;
        uint64_t n = event.transfer.bytes_completed;
        if (ep == USB_EP_OUT && event.transfer.status == UsbDeviceTransferStatusCompleteOK &&
            n && n <= 511 && usb_connected) {
            unsigned bytes = umi26_answer(usb_rx_buf, n, usb_tx_buf);
            if (!EFI_ERROR(USB->send(USB_EP_IN, bytes, usb_tx_buf))) umi26_io_state = U6_TX;
            return;
        }
    }
    if (usb_connected && umi26_io_state == U6_IDLE &&
        !EFI_ERROR(USB->send(USB_EP_OUT, 511, usb_rx_buf))) umi26_io_state = U6_RX;
}
#endif
