/* Xiaomi Mi 10, supervised RAM-only diagnostic profile.
 * Included by the staged UMI loader and the native tests. No MMIO here. */
#ifndef UMI26_H
#define UMI26_H

#define UMI26_LOG_BYTES 0x100000ULL
#define UMI26_MAX_WINDOW 0x1f0000000ULL
#define UMI26_DISPLAY_BASE 0x9c000000ULL
#define UMI26_DISPLAY_BYTES 0x02400000ULL

_Static_assert(BOOT_LINE_LENGTH == 1024, "26 command line");
_Static_assert(sizeof(struct boot_args) == 1152, "26 boot_args");
_Static_assert(__builtin_offsetof(struct boot_args, commandLine) == 108, "line");
_Static_assert(__builtin_offsetof(struct boot_args, bootFlags) == 1136, "flags");
_Static_assert(__builtin_offsetof(struct boot_args, memSizeActual) == 1144, "RAM");
_Static_assert(sizeof(struct boot_args) <= PAGE_SIZE_MAX, "one boot argument page");

/* The published UMI memory map reserves this display interval. Accept a
 * padded pitch, but reject a mode that could extend past the mapping. */
static int
umi26_display_ok(uint64_t base, uint64_t size, uint32_t width, uint32_t height,
                 uint32_t pixels_per_row, uint32_t format)
{
    if (width != 1080 || height != 2340 || pixels_per_row < width || format > 1)
        return 0;
    uint64_t bytes = (uint64_t)pixels_per_row * 4 * height;
    uint64_t limit = UMI26_DISPLAY_BASE + UMI26_DISPLAY_BYTES;
    return base >= UMI26_DISPLAY_BASE && base < limit && !(base & 3) &&
           bytes <= size && bytes <= limit - base;
}

/* This is a layout declaration, not proof of the kernel's provenance. */
static int
umi26_marker(const char *text, uint32_t length)
{
    return length == 8 && memcmp(text, "umi:1024", 8) == 0;
}

static int
umi26_terminated(const char *s, uint32_t size)
{
    if (!size || s[size-1]) return 0;
    for (uint32_t i = 0; i + 1 < size; ++i)
        if (!s[i]) return 0;
    return 1;
}

/* First bring-up uses CPU 7, leaving the loader core available to supervise.
 * Do not accept disk drivers, persistent volumes or power policy switches. */
static int
umi26_args_ok(const char *s)
{
    static const char *const options[] = {"bootcpu=7", "cpus=1", "-v"};
    unsigned seen = 0;
    while (*s) {
        while (*s == ' ') ++s;
        if (!*s) break;
        const char *start = s;
        while (*s && *s != ' ') ++s;
        unsigned length = (unsigned)(s - start);
        unsigned bit = 0;
        for (unsigned i = 0; i < sizeof(options)/sizeof(options[0]); ++i) {
            if (str_len(options[i]) == length && !memcmp(start, options[i], length))
                bit = 1u << i;
        }
        if (!bit || (seen & bit)) return 0;
        seen |= bit;
    }
    return (seen & 3u) == 3u;
}

static int
umi26_cmdline_fits(uint32_t prefix, const char *extra)
{
    return prefix < BOOT_LINE_LENGTH && str_len(extra) < BOOT_LINE_LENGTH - prefix;
}

/* Bound the complete memory claim before subtracting the panic-log tail.
 * top, the first free byte, already includes the DT and boot argument page. */
static int
umi26_window_ok(uint64_t base, uint64_t size, uint64_t top)
{
    const uint64_t reserve = UMI26_LOG_BYTES + 0x4000000ULL;
    if (!base || size < reserve || size > UMI26_MAX_WINDOW ||
        base > ~(uint64_t)0 - size || top <= base || top - base > size - reserve)
        return 0;
    if (base < PAYLOAD_BASE + PAYLOAD_MAX_SIZE && base + size > PAYLOAD_BASE)
        return 0;
    if (base < UMI26_DISPLAY_BASE + UMI26_DISPLAY_BYTES &&
        base + size > UMI26_DISPLAY_BASE)
        return 0;
    return 1;
}

#endif
