/* Fixed M11 test fixture. The caller owns the 64 KiB tree slot immediately
 * followed by a 16 KiB argument page, and handles cache maintenance.
 * No address in the fixture is dereferenced by this builder or checker. */
#ifndef UMI26_M11_HANDOFF_H
#define UMI26_M11_HANDOFF_H
#include "umi26_layout.h"

#define M11_DT_LENGTH 952u
#define M11_DT_PHYS 0x140040000ULL
#define M11_DT_VIRT (UMI26_VIRT_BASE + (M11_DT_PHYS - 0x100000000ULL))
#define M11_TOP (M11_DT_PHYS + UMI26_DT_BYTES + UMI26_PAGE_BYTES)
_Static_assert(M11_DT_VIRT == 0xfffffff044040000ULL && M11_TOP == 0x140054000ULL,
               "must agree with CPU 7");

/* The fixed offsets also let the QEMU harness use the ABI without EFI's
 * private declarations. The test compares every byte with the guest writer. */
struct m11_args_wire {
    uint32_t revision_version, pad0;
    uint64_t virt, phys, usable, top, video[6];
    uint32_t machine, pad1;
    uint64_t tree;
    uint32_t tree_length;
    char command[1024];
    uint32_t pad2;
    uint64_t flags, actual;
};
_Static_assert(sizeof(struct m11_args_wire) == 1152 &&
               __builtin_offsetof(struct m11_args_wire, tree) == 96 &&
               __builtin_offsetof(struct m11_args_wire, command) == 108 &&
               __builtin_offsetof(struct m11_args_wire, actual) == 1144, "ARM64 boot_args");

/* Fixed-width property names and 4-byte padding follow the flattened Apple
 * tree format. Emit or compare from the same bounded source. Never use a
 * count, pointer or length read from the test window to control a loop. */
struct m11_stream {
    volatile uint8_t *page;
    unsigned pos;
    int check, ok;
};

static void m11_block(struct m11_stream *s, const void *bytes, unsigned n)
{
    const uint8_t *src = (const uint8_t *)bytes;
    if (n > UMI26_DT_BYTES + UMI26_PAGE_BYTES - s->pos) {
        s->ok = 0;
        return;
    }
    for (unsigned i = 0; i < n; ++i) {
        uint8_t b = src ? src[i] : 0;
        if (s->check) s->ok &= s->page[s->pos] == b;
        else s->page[s->pos] = b;
        ++s->pos;
    }
}

static void m11_prop(struct m11_stream *s, const char *key, const void *value, uint32_t n)
{
    unsigned k = 0;
    while (k < 32 && key[k]) ++k;
    if (k == 32) { s->ok = 0; return; }
    m11_block(s, key, k);
    m11_block(s, 0, 32 - k);
    m11_block(s, &n, 4);
    m11_block(s, value, n);
    m11_block(s, 0, (0u - n) & 3u);
}

static void m11_node(struct m11_stream *s, uint32_t props, uint32_t children,
                     const char *name, unsigned size)
{
    m11_block(s, &props, 4);
    m11_block(s, &children, 4);
    m11_prop(s, "name", name, size);
}

static int m11_fixture(volatile uint8_t *page, uint64_t token, int check)
{
    static const struct m11_args_wire args = {
        .revision_version = 0x00020002, .virt = UMI26_VIRT_BASE,
        .phys = 0x100000000ULL, .usable = 0x80000000ULL - UMI26_LOG_BYTES, .top = M11_TOP,
        .video = {UMI26_DISPLAY_BASE, 0, 4320, 1080, 2340, 32},
        .tree = M11_DT_VIRT, .tree_length = M11_DT_LENGTH, .command = "bootcpu=7 cpus=1",
        .actual = 0x80000000ULL - UMI26_LOG_BYTES
    };
    static const uint64_t window = 0x80000000ULL, hz = 19200000;
    static const uint32_t logical = 0;
    static const uint64_t ranges[] = {0, 0x100000, 0x3ff00000};
#ifdef UMI26_M9_VIRT
    static const char method[] = "hvc";
    static const uint32_t affinity = 7;
    static const uint64_t gic[] = {0x07f00000, 0x10000, 0x07fa0000, 0x100000};
#else
    static const char method[] = UMI26_PSCI_METHOD;
    static const uint32_t affinity = UMI26_AFFINITY;
    static const uint64_t gic[] = {UMI26_GIC_DIST - 0x100000, 0x10000,
                                   UMI26_GIC_RD - 0x100000, 0x100000};
#endif
    if (!page || !token || !umi26_layout_ok(args.phys, args.usable, args.top, args.virt,
                                            args.tree, args.tree_length)) return 0;
    struct m11_stream s = {page, 0, check, 1};
    m11_node(&s, 1, 3, "device-tree", sizeof("device-tree"));
    m11_node(&s, 7, 0, "chosen", sizeof("chosen"));
    m11_prop(&s, "run-token", &token, sizeof(token));
    m11_prop(&s, "darwin-board", "umi", sizeof("umi"));
    m11_prop(&s, "hakios-board", "umi", sizeof("umi"));
    m11_prop(&s, "psci-method", method, sizeof(method));
    m11_prop(&s, "dram-base", &args.phys, sizeof(args.phys));
    m11_prop(&s, "dram-size", &window, sizeof(window));
    m11_node(&s, 1, 1, "cpus", sizeof("cpus"));
    m11_node(&s, 6, 0, "cpu0", sizeof("cpu0"));
    m11_prop(&s, "reg", &affinity, sizeof(affinity));
    m11_prop(&s, "cpu-id", &logical, sizeof(logical));
    m11_prop(&s, "state", "running", sizeof("running"));
    m11_prop(&s, "timebase-frequency", &hz, sizeof(hz));
    m11_prop(&s, "fixed-frequency", &hz, sizeof(hz));
    m11_node(&s, 2, 1, "arm-io", sizeof("arm-io"));
    m11_prop(&s, "ranges", ranges, sizeof(ranges));
    m11_node(&s, 3, 0, "gic", sizeof("gic"));
    m11_prop(&s, "compatible", "arm,gic-v3", sizeof("arm,gic-v3"));
    m11_prop(&s, "reg", gic, sizeof(gic));
    if (!s.ok || s.pos != M11_DT_LENGTH) return 0;
    m11_block(&s, 0, UMI26_DT_BYTES - s.pos);
    m11_block(&s, &args, sizeof(args));
    m11_block(&s, 0, UMI26_PAGE_BYTES - sizeof(args));
    return s.ok && s.pos == UMI26_DT_BYTES + UMI26_PAGE_BYTES;
}

static int m11_check(volatile uint8_t *page, uint64_t token)
{
    return m11_fixture(page, token, 1);
}

static int m11_prepare(volatile uint8_t *page, uint64_t token)
{
    return m11_fixture(page, token, 0) && m11_check(page, token);
}
#endif
