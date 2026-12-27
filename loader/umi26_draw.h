/* Visible diagnostics for the standalone RAM test. No font protocol, heap,
 * storage or console needed. SCREEN and GOP have passed umi26_display_ok. */
#ifndef UMI26_DRAW_H
#define UMI26_DRAW_H

static const uint8_t umi26_font[][7] = {
    /* A-Z, followed by digits 0-9. One 5-bit row per byte. */
    {14,17,17,31,17,17,17}, {30,17,17,30,17,17,30}, {15,16,16,16,16,16,15},
    {30,17,17,17,17,17,30}, {31,16,16,30,16,16,31}, {31,16,16,30,16,16,16},
    {15,16,16,23,17,17,15}, {17,17,17,31,17,17,17}, {31,4,4,4,4,4,31},
    {7,2,2,2,2,18,12}, {17,18,20,24,20,18,17}, {16,16,16,16,16,16,31},
    {17,27,21,21,17,17,17}, {17,25,25,21,19,19,17}, {14,17,17,17,17,17,14},
    {30,17,17,30,16,16,16}, {14,17,17,17,21,18,13}, {30,17,17,30,20,18,17},
    {15,16,16,14,1,1,30}, {31,4,4,4,4,4,4}, {17,17,17,17,17,17,14},
    {17,17,17,17,17,10,4}, {17,17,17,21,21,21,10}, {17,17,10,4,10,17,17},
    {17,17,10,4,4,4,4}, {31,1,2,4,8,16,31},
    {14,17,19,21,25,17,14}, {4,12,4,4,4,4,14}, {14,17,1,2,4,8,31},
    {30,1,1,14,1,1,30}, {2,6,10,18,31,2,2}, {31,16,16,30,1,1,30},
    {14,16,16,30,17,17,14}, {31,1,2,4,8,8,8}, {14,17,17,14,17,17,14},
    {14,17,17,15,1,1,14},
};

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

static void
umi26_text(unsigned x, unsigned y, unsigned scale, const char *label, uint32_t rgb)
{
    for (; *label; ++label, x += 6 * scale) {
        unsigned c = (unsigned char)*label;
        if (c >= 'A' && c <= 'Z') c -= 'A';
        else if (c >= '0' && c <= '9') c = 26 + c - '0';
        else continue;
        for (unsigned j = 0; j < 7; ++j)
            for (unsigned i = 0; i < 5; ++i)
                if (umi26_font[c][j] & (16u >> i))
                    umi26_rect(x + i * scale, y + j * scale, scale, scale, rgb);
    }
}

/* Full redraw only on a selection or phase change. The timer band changes
 * once per second. Do not touch stride padding or read back display RAM. */
static void
umi26_paint(unsigned seconds, int returning, int ios)
{
    static unsigned last_state = 99, last_seconds = 99;
    unsigned state = (unsigned)(!!returning * 2 + !!ios);
    int full = state != last_state;
    if (!full && last_seconds == seconds) return;
    last_state = state;
    last_seconds = seconds;
    const uint32_t bg = 0x0c141e, light = 0xecf4fa, dim = 0xa7bccc;
    const uint32_t accent = 0x77edc5, panel = 0x1a2937;
    if (full) {
        umi26_rect(0, 0, 1080, 2340, bg);
        umi26_rect(92, 296, 30, 30, accent);
        umi26_text(152, 290, 6, "MI 10   RAM TEST 02", accent);
        umi26_text(92, 444, 16, "BOOT MENU", light);
        umi26_rect(92, 658, 896, 3, panel);
        int highlight = ios && !returning;
        umi26_rect(92, 794, 896, 230, highlight ? panel : accent);
        umi26_text(148, 870, 11, "ANDROID", highlight ? light : bg);
        umi26_rect(92, 1052, 896, 230, highlight ? accent : panel);
        umi26_text(148, 1130, 10, "IOS 26", highlight ? bg : light);
        umi26_text(546, 1148, 5, "NOT INSTALLED", highlight ? bg : dim);
        if (returning) {
            umi26_text(92, 1430, 8, "RETURN TO ANDROID", accent);
            if (ios) umi26_text(92, 1544, 6, "NO IOS KERNEL", dim);
        } else {
            umi26_text(92, 1430, 7, "VOL DOWN", light);
            umi26_text(552, 1430, 7, "CHANGE", dim);
            umi26_text(92, 1544, 7, "POWER", light);
            umi26_text(552, 1544, 7, "CONFIRM", dim);
        }
    }
    unsigned total = returning ? UMI_MENU_RESET_SECONDS : UMI_MENU_TIMEOUT_SECONDS;
    if (seconds > total) seconds = total;
    char value[] = "00 S";
    value[0] = '0' + seconds / 10;
    value[1] = '0' + seconds % 10;
    umi26_rect(92, 1840, 896, 152, bg);
    umi26_text(92, 1840, 7, returning ? "RESTART IN" : "TIMEOUT IN", dim);
    umi26_text(804, 1840, 7, value, accent);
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
#endif
