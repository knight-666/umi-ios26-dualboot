/* Visible diagnostics for the standalone RAM test. No font protocol, heap,
 * storage or console needed. SCREEN and GOP have passed umi26_display_ok. */
#ifndef UMI26_DRAW_H
#define UMI26_DRAW_H
#include "umi26_observe.h"
#ifdef UMI26_M12
#include "umi26_m12.h"
#ifdef UMI26_M18
#define UMI26_MENU_ID "ZH-M18"
#elif defined(UMI26_M17)
#define UMI26_MENU_ID "ZH-M17"
#elif defined(UMI26_M16)
#define UMI26_MENU_ID "ZH-M16"
#elif defined(UMI26_M15)
#define UMI26_MENU_ID "ZH-M15"
#elif defined(UMI26_M14)
#define UMI26_MENU_ID "ZH-M14"
#elif defined(UMI26_M13)
#define UMI26_MENU_ID "ZH-M13"
#else
#define UMI26_MENU_ID "ZH-M12"
#endif
#elif defined(UMI26_HEARTBEAT)
#include "umi26_heartbeat.h"
#ifdef UMI26_HANDOFF
#define UMI26_MENU_ID "ZH-M11"
#elif defined(UMI26_MMU_TEST)
#define UMI26_MENU_ID "ZH-M10"
#else
#define UMI26_MENU_ID "ZH-M9"
#endif
#elif defined(UMI26_EXCHANGE)
#include "umi26_exchange.h"
#define UMI26_MENU_ID "ZH-M8"
#elif defined(UMI26_MEMORY_TEST)
#include "umi26_memory.h"
static unsigned umi26_memory_result = M7_NOT_RUN;
#define UMI26_MENU_ID "ZH-M7"
#elif defined(UMI26_CORE7)
#include "umi26_core7.h"
#ifdef UMI26_USB_REPORT
#define UMI26_MENU_ID "ZH-U6"
#elif defined(UMI26_FEATURES)
#define UMI26_MENU_ID "ZH-06"
#else
#define UMI26_MENU_ID "ZH-05"
#endif
#else
#define UMI26_MENU_ID "ZH-04"
#endif

struct caption {
    uint16_t width, height, length;
    const char *data;
};
#include "umi26_labels.h"
#if defined(UMI26_CORE7) || defined(UMI26_MEMORY_TEST)
#include "umi26_labels5.h"
#endif
#ifdef UMI26_FEATURES
#include "umi26_labels6.h"
#endif

static void
umi26_rect(unsigned x, unsigned y, unsigned w, unsigned h, uint32_t rgb)
{
    if (x >= SCREEN.width || y >= SCREEN.height || w > SCREEN.width - x ||
        h > SCREEN.height - y) return;
    if (GOP->mode->info->pixel_format == 0)
        rgb = ((rgb & 255) << 16) | (rgb & 0xff00) | ((rgb >> 16) & 255);
    for (unsigned j = 0; j < h; ++j) {
        volatile uint32_t *row = (volatile uint32_t *)(uintptr_t)
            (SCREEN.base + (uint64_t)(y + j) * SCREEN.stride);
        for (unsigned i = 0; i < w; ++i) row[x + i] = rgb;
    }
}

/* Decode antialiased horizontal spans over a known solid background. */
static int
umi26_label(unsigned x, unsigned mid, const struct caption *label, uint32_t fg, uint32_t bg)
{
    uint32_t colors[16] = {0};
    unsigned row = 0, col = 0;
    if (!label->width || !label->height || mid < label->height / 2 ||
        x > SCREEN.width || label->width > SCREEN.width - x ||
        mid > SCREEN.height || (label->height + 1u) / 2 > SCREEN.height - mid) return 0;
    for (unsigned i = 1; i <= 15; ++i)
        for (unsigned shift = 0; shift < 24; shift += 8) {
            unsigned a = (fg >> shift) & 255, b = (bg >> shift) & 255;
            colors[i] |= ((a * i + b * (15 - i) + 7) / 15) << shift;
        }
    const uint8_t *bytes = (const uint8_t *)label->data;
    for (unsigned off = 0; off < label->length;) {
        unsigned code = bytes[off++], count = (code & 15) + 1;
        if (count == 16) {
            if (off == label->length) return 0;
            count += bytes[off++];
        }
        if (count > label->width - col || row >= label->height) return 0;
        if (code >> 4)
            umi26_rect(x + col, mid - label->height / 2 + row, count, 1, colors[code >> 4]);
        col += count;
        if (col == label->width) { col = 0; ++row; }
    }
    return row == label->height && !col;
}

static void
umi26_number(unsigned right, unsigned y, unsigned value, uint32_t fg, uint32_t bg)
{
    if (value > 9999) {
        umi26_label(right - zh_unknown.width, y, &zh_unknown, fg, bg);
        return;
    }
    do {
        const struct caption *digit = zh_digits[value % 10];
        right -= 40;
        umi26_label(right, y, digit, fg, bg);
        value /= 10;
    } while (value);
}

/* Full redraw only on a selection or phase change. The timer band changes
 * once per second. Do not touch stride padding or read back display RAM. */
static void
umi26_paint(unsigned seconds, int returning, int ios)
{
    static unsigned last_state = 99, last_seconds = 99;
    unsigned state = (unsigned)(!!returning * 2 + !!ios);
#ifdef UMI26_CORE7
    state += 4 * umi26_result7.status;
#endif
    int full = state != last_state;
    if (!full && last_seconds == seconds) return;
    last_state = state;
    last_seconds = seconds;
    const uint32_t bg = 0x0c141e, light = 0xecf4fa, dim = 0xa7bccc;
    const uint32_t accent = 0x77edc5, panel = 0x1a2937;
    if (full) {
        umi26_rect(0, 0, 1080, 2340, bg);
        umi26_rect(92, 150, 30, 30, accent);
#ifdef UMI26_USB_REPORT
        umi26_rect(958, 150, 30, 30, accent);
#endif
#ifdef UMI26_CORE7
        const struct caption *const results[] = {
            &zh_waiting7, &zh_pass7, &zh_env7, &zh_busy7, &zh_refused7,
            &zh_timeout7, &zh_invalid7, &zh_off7, &zh_query7
        };
        const struct umi26_probe *r = &umi26_result7;
        unsigned status = r->status <= C7_QUERY_FAILED ? r->status : C7_INVALID;
#ifdef UMI26_FEATURES
        umi26_label(152, 165, &zh_version6, accent, bg);
        umi26_label(92, 326, &zh_features6, light, bg);
#else
        umi26_label(152, 165, &zh_version5, accent, bg);
        umi26_label(92, 326, &zh_probe7, light, bg);
#endif
        umi26_rect(92, 454, 896, 3, panel);
        umi26_label(92, 566, results[status], status == C7_OK ? accent : light, bg);
        umi26_label(92, 695, &zh_watch7, dim, bg);
        umi26_number(447, 695, umi26_snapshot.core, light, bg);
        umi26_label(535, 695, &zh_code7, dim, bg);
        umi26_number(988, 695, status * 100 + (r->code < 100 ? r->code : 99), light, bg);
#ifdef UMI26_FEATURES
        umi26_label(480, 1375, &zh_cpu0, dim, bg);
        umi26_label(800, 1375, &zh_cpu7, dim, bg);
        const unsigned flags[] = {umi26_feature0, umi26_feature7};
        for (unsigned row = 0; row < 2; ++row) {
            unsigned mid = 1495 + row * 112;
            umi26_label(92, mid, row ? &zh_generic6 : &zh_address6, light, bg);
            for (unsigned col = 0; col < 2; ++col) {
                const struct caption *label = flags[col] == UMI26_UNKNOWN ? &zh_unknown :
                    (flags[col] & (1u << row)) ? &zh_reported6 : &zh_absent6;
                umi26_label(548 + col * 320 - label->width / 2, mid, label,
                            label == &zh_reported6 ? accent : light, bg);
            }
        }
#else
        umi26_label(92, 1440, &zh_reply7, dim, bg);
        umi26_number(447, 1440, r->core, light, bg);
        umi26_label(535, 1440, &zh_level, dim, bg);
        umi26_number(988, 1440, r->level, light, bg);
        umi26_label(92, 1570, &zh_page, dim, bg);
        const struct caption *support = r->granule == UMI26_UNKNOWN ? &zh_unknown :
                                        r->granule ? &zh_yes : &zh_no;
        umi26_label(447 - support->width, 1570, support, light, bg);
#endif
        if (returning) umi26_label(92, 1710, &zh_return, accent, bg);
#else
#ifdef UMI26_MEMORY_TEST
        umi26_label(152, 165, &zh_ram, accent, bg);
        umi26_label(460, 165, &zh_code7, dim, bg);
        umi26_number(740, 165, umi26_memory_result, light, bg);
#if defined(UMI26_M17) || defined(UMI26_M18)
        /* At 40 pixels per digit the three-digit count occupies x=824..943.
         * Leave space between stage and count and before the USB dot at 958. */
        umi26_number(802, 165, m12_stage, accent, bg);
#ifdef UMI26_M18
        umi26_number(944, 165, m18_count <= 600 ? m18_count : 10000, light, bg);
#else
        umi26_number(944, 165, m17_count <= 600 ? m17_count : 10000, light, bg);
#endif
#elif defined(UMI26_M14) || defined(UMI26_M15) || defined(UMI26_M16)
        umi26_number(828, 165, m12_stage, accent, bg);
#ifdef UMI26_M16
        umi26_number(916, 165, m16_count <= 1 ? m16_count : 10000, light, bg);
#elif defined(UMI26_M15)
        umi26_number(916, 165, m15_count <= 5 ? m15_count : 10000, light, bg);
#else
        umi26_number(916, 165, m14_count > 2 ? 2 : m14_count, light, bg);
#endif
#elif defined(UMI26_M12)
        umi26_number(916, 165, m12_stage, accent, bg);
#elif defined(UMI26_HEARTBEAT)
        umi26_number(916, 165, m9_beats, accent, bg);
#elif defined(UMI26_EXCHANGE)
        umi26_number(916, 165, m8_rounds, accent, bg);
#endif
#else
        umi26_label(152, 165, &zh_version, accent, bg);
#endif
        umi26_label(92, 330, &zh_title, light, bg);
        umi26_rect(92, 476, 896, 3, panel);
        umi26_label(92, 554, &zh_core, dim, bg);
        umi26_number(447, 554, umi26_snapshot.core, light, bg);
        umi26_label(535, 554, &zh_level, dim, bg);
        umi26_number(988, 554, umi26_snapshot.level, light, bg);
        umi26_label(92, 674, &zh_page, dim, bg);
        const struct caption *page = umi26_snapshot.granule == UMI26_UNKNOWN ? &zh_unknown :
            (umi26_snapshot.granule ? &zh_yes : &zh_no);
        umi26_label(447 - page->width, 674, page, page == &zh_yes ? accent : light, bg);
        umi26_label(535, 674, &zh_ram, dim, bg);
        if (umi26_snapshot.mib == UMI26_UNKNOWN) {
            umi26_number(988, 674, UMI26_UNKNOWN, light, bg);
        } else {
            umi26_number(898, 674, umi26_snapshot.mib, light, bg);
            umi26_label(988 - zh_mib.width, 674, &zh_mib, dim, bg);
        }
#endif
        int highlight = ios && !returning;
        uint32_t android_bg = highlight ? panel : accent;
        uint32_t ios_bg = highlight ? accent : panel;
        umi26_rect(92, 794, 896, 230, android_bg);
        umi26_label(148, 909, &zh_android, highlight ? light : bg, android_bg);
        umi26_label(934 - zh_current.width, 909, &zh_current, highlight ? dim : bg, android_bg);
        umi26_rect(92, 1052, 896, 230, ios_bg);
        umi26_label(148, 1167, &zh_ios, highlight ? bg : light, ios_bg);
        umi26_label(934 - zh_absent.width, 1167, &zh_absent, highlight ? bg : dim, ios_bg);
#ifndef UMI26_CORE7
        if (returning) {
            umi26_label(92, 1456, &zh_return, accent, bg);
            if (ios) umi26_label(92, 1570, &zh_reason, dim, bg);
        } else {
            umi26_label(92, 1456, &zh_volume, light, bg);
            umi26_label(552, 1456, &zh_change, dim, bg);
            umi26_label(92, 1570, &zh_power, light, bg);
            umi26_label(552, 1570, &zh_confirm, dim, bg);
        }
#endif
    }
    unsigned total = returning ? UMI_MENU_RESET_SECONDS : UMI_MENU_TIMEOUT_SECONDS;
    if (seconds > total) seconds = total;
    umi26_rect(92, 1840, 896, 152, bg);
    umi26_label(92, 1880, returning ? &zh_restart : &zh_timeout, dim, bg);
    if (seconds >= 10) umi26_label(838, 1880, zh_digits[seconds / 10], accent, bg);
    umi26_label(878, 1880, zh_digits[seconds % 10], accent, bg);
    umi26_label(934, 1880, &zh_seconds, accent, bg);
    umi26_rect(92, 1960, 896, 16, panel);
    umi26_rect(92, 1960, 896 * seconds / total, 16, accent);
    clean_dcache(SCREEN.base + (full ? 0 : 1840 * SCREEN.stride),
                 SCREEN.base + (full ? SCREEN.height : 1992) * SCREEN.stride);
}

static void
umi26_paint_tick(void)
{
    int returning = !umi_menu.deadline;
    uint64_t end = returning ? reboot_after_kernel_deadline : umi_menu.deadline;
    uint64_t now = READ_SYSREG(CNTVCT_EL0), hz = READ_SYSREG(CNTFRQ_EL0);
    unsigned seconds = end > now && hz ? (unsigned)(1 + (end - now - 1) / hz) : 0;
    umi26_paint(seconds, returning, umi_menu.ios);
}

static void
umi26_preview_start(void)
{
    umi_menu_open();
#ifdef UMI26_CORE7
    umi26_paint_tick();
    umi26_probe7();
    umi26_paint_tick();
#endif
}
#endif
