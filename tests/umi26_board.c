/* Connect the staged loader writer to the staged Darwin built-in board
 * selector. The tiny DT adapter below models one leaf, not the XNU runtime. */
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include "drivers/board/board.h"
#include "board_table.h"
#include "efi.h"
#include "arch/arm64/boot/src/platform.h"
#define platform original_platform
#define platform_umi original_umi
#include "umi_platform.inc"
#undef platform_umi
#undef platform

#define str_len strlen
#include "dt.inc"
#undef str_len

typedef const uint8_t *DTEntry;
enum { kSuccess = 0 };
static _Alignas(8) uint8_t node[256];
static size_t length;

static int SecureDTGetProperty(DTEntry n, const char *key, const void **value, unsigned *size)
{
    uint32_t count;
    if (n != node || length < 8) return -1;
    memcpy(&count, n, 4);
    size_t pos = 8;
    for (uint32_t i = 0; i < count; ++i) {
        if (length - pos < 36) return -1;
        uint32_t len;
        memcpy(&len, n + pos + 32, 4);
        const uint8_t *name = n + pos;
        pos += 36;
        size_t padded = ((size_t)len + 3) & ~(size_t)3;
        if (padded > length - pos) return -1;
        if (strncmp((const char *)name, key, 32) == 0) {
            *value = n + pos;
            *size = len;
            return kSuccess;
        }
        pos += padded;
    }
    return -1;
}

static int SecureDTLookupEntry(DTEntry parent, const char *path, DTEntry *chosen)
{
    const void *value;
    unsigned size;
    if (parent || strcmp(path, "/chosen") ||
        SecureDTGetProperty(node, "name", &value, &size) != kSuccess ||
        size != sizeof("chosen") || memcmp(value, "chosen", size)) return -1;
    *chosen = node;
    return kSuccess;
}

/* Both dynamic fallback paths are out of scope for the compiled table. */
#ifdef _HAKIOS_BOARD_H
#define darwin_board hakios_board
#define darwin_board_has hakios_board_has
#define DARWIN_BACKLIGHT_SOFT HAKIOS_BACKLIGHT_SOFT
#else
static bool darwin_opencore_import(struct darwin_board *b) { (void)b; return false; }
static bool darwin_uefi_import(struct darwin_board *b) { (void)b; return false; }
#endif
#include "lookup.inc"

static void reset_lookup(void)
{
    found = NULL;
#ifndef _HAKIOS_BOARD_H
    board_source = "none";
#endif
    looked = false;
}

static void rejected(const char *name, const char *bytes, unsigned len)
{
    reset_lookup();
    struct dt_writer w = {.base = node, .cur = node, .end = node + sizeof(node)};
    dt_begin(&w, name);
    dt_prop_str(&w, "hakios-board", "umi");
    if (bytes) dt_prop(&w, "darwin-board", bytes, len);
    dt_end(&w);
    assert(!w.overflow && !w.depth);
    length = (size_t)(w.cur - node);
    assert(!darwin_board());
#ifndef _HAKIOS_BOARD_H
    assert(!strcmp(board_source, "none"));
#endif
}

int main(void)
{
    struct dt_writer w = {.base = node, .cur = node, .end = node + sizeof(node)};
    const struct original_platform *plat = &original_umi;
    assert(!strcmp(plat->name, platform_umi.name));
    assert(plat->io_base == platform_umi.io_base && plat->io_size == platform_umi.io_size);
    assert(plat->io_base == 0x100000 && plat->io_base + plat->io_size == 0x40000000);
    assert(plat->io_size >= 0x1f0000 && plat->gic_dist == 0x17a00000 &&
           plat->gic_redist == 0x17a60000);
    assert(plat->gic_dist == platform_umi.gic_dist && plat->gic_redist == platform_umi.gic_redist);
    assert(plat->cores == platform_umi.cores && plat->core_shift == platform_umi.core_shift);
    assert(plat->small_cores == platform_umi.small_cores && plat->psci_hvc == platform_umi.psci_hvc);
    assert(plat->fb_base == platform_umi.fb_base && platforms[0] == &platform_umi);
    assert(!platform_umi.own.first_lba && !platform_umi.own.last_lba && !platform_umi.own.write_first);
    dt_begin(&w, "chosen");
#include "publish.inc"
    dt_end(&w);
    assert(!w.overflow && !w.depth);
    length = (size_t)(w.cur - node);
    const struct darwin_board *b = darwin_board();
    assert(b);
#ifndef _HAKIOS_BOARD_H
    assert(!strcmp(board_source, "built-in"));
#endif
    assert(!strcmp(b->name, "umi") && !strcmp(b->soc, "sm8250"));
    assert(!darwin_board_has(UINT32_MAX) && b->backlight.type == DARWIN_BACKLIGHT_SOFT);
    reset_lookup();
    --length;
    assert(!darwin_board()); /* final property truncated */
    rejected("chosen", NULL, 0);
    rejected("chosen", "umi", 3);
    rejected("chosen", "umi\0x", 5);
    rejected("chosen", "cas", 4);
    rejected("other", "umi", 4);
    puts("PASS: loader /chosen -> built-in umi (sm8250), six invalid nodes rejected");
    return 0;
}
