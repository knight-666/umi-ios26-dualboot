/* Intended for the UMI single-core diagnostic only. The caller supplies the
 * same boot_args that PE_boot_args and SecureDTInit were initialized from. */
#include <pexpert/pexpert.h>
#include <pexpert/device_tree.h>
#ifdef ARM64_BOARD_CONFIG_UMI
#include <pexpert/protos.h>
#else
#include <libkern/libkern.h>
#endif
#include "umi26_early.h"
#include "umi26_layout.h"
#include "umi26_board_api.h"

_Static_assert(sizeof(boot_args) == 1152, "unexpected XNU boot_args size");
_Static_assert(BOOT_LINE_LENGTH == 1024, "expected XNU 12377 command line");

static bool
matches(DTEntry chosen, const char *name, const void *expected, unsigned length)
{
    const void *data;
    unsigned size;
    return SecureDTGetProperty(chosen, name, &data, &size) == kSuccess &&
           size == length && !memcmp(data, expected, length);
}

enum umi26_result
umi26_check_early(const boot_args *a)
{
    DTEntry chosen;
    if (!a || a->Version != 2 || a->Revision != 2 || !a->deviceTreeP ||
        !a->deviceTreeLength)
        return UMI26_BAD_ABI;
    unsigned end = 0;
    while (end < sizeof(a->CommandLine) && a->CommandLine[end]) ++end;
    if (end == sizeof(a->CommandLine)) return UMI26_BAD_ABI;
    if (a->memSize != a->memSizeActual ||
        !umi26_layout_ok(a->physBase, a->memSize, a->topOfKernelData, a->virtBase,
                         (uint64_t)a->deviceTreeP, a->deviceTreeLength))
        return UMI26_BAD_RAM;
    if (SecureDTLookupEntry(NULL, "/chosen", &chosen) != kSuccess ||
        !matches(chosen, "darwin-board", "umi", 4) ||
        !matches(chosen, "hakios-board", "umi", 4))
        return UMI26_BAD_BOARD;
    const umi26_board_t *board = UMI26_BOARD_LOOKUP();
    if (!board || strcmp(board->name, "umi") || strcmp(board->soc, "sm8250"))
        return UMI26_BAD_BOARD;
    if (!matches(chosen, "psci-method", UMI26_PSCI_METHOD, 4)) return UMI26_BAD_PSCI;

    uint64_t window = a->memSize + UMI26_LOG_BYTES;
    if (!matches(chosen, "dram-base", &a->physBase, sizeof(a->physBase)) ||
        !matches(chosen, "dram-size", &window, sizeof(window)))
        return UMI26_BAD_RAM;
    const Boot_Video *v = &a->Video;
#if defined(UMI26_M16) || defined(UMI26_M17) || defined(UMI26_M18)
    _Static_assert(sizeof(Boot_Video) == 48, "unexpected video ABI");
    static const Boot_Video no_video = {0};
    if (memcmp(v, &no_video, sizeof(no_video))) return UMI26_BAD_DISPLAY;
#else
    if (v->v_width != 1080 || v->v_height != 2340 || (v->v_depth & 255) != 32 ||
        v->v_baseAddr < 0x9c000000 || v->v_baseAddr >= 0x9e400000 ||
        (v->v_baseAddr & 3) || (v->v_rowBytes & 3) || v->v_rowBytes < 1080 * 4 ||
        v->v_rowBytes > (0x9e400000 - v->v_baseAddr) / 2340)
        return UMI26_BAD_DISPLAY;
#endif
    int bootcpu = -1, cpus = -1;
    if (!PE_parse_boot_argn("bootcpu", &bootcpu, sizeof(bootcpu)) ||
        bootcpu != (int)UMI26_BOOT_CPU ||
        !PE_parse_boot_argn("cpus", &cpus, sizeof(cpus)) || cpus != 1)
        return UMI26_BAD_CPU;

    /* Logical CPU 0 is physical core 7 on UMI, or the only virt CPU. */
    DTEntry cpu, extra;
    const uint32_t core = UMI26_AFFINITY, logical = 0;
    if (SecureDTLookupEntry(NULL, "/cpus/cpu0", &cpu) != kSuccess ||
        !matches(cpu, "reg", &core, sizeof(core)) ||
        !matches(cpu, "cpu-id", &logical, sizeof(logical)) ||
        !matches(cpu, "state", "running", sizeof("running")) ||
        SecureDTLookupEntry(NULL, "/cpus/cpu1", &extra) == kSuccess)
        return UMI26_BAD_CPU;
    const void *rate;
    unsigned width;
    uint64_t hz;
    if (SecureDTGetProperty(cpu, "timebase-frequency", &rate, &width) != kSuccess ||
        width != sizeof(hz)) return UMI26_BAD_TIMER;
    memcpy(&hz, rate, sizeof(hz));
    if (hz != 19200000 || !matches(cpu, "fixed-frequency", &hz, sizeof(hz)))
        return UMI26_BAD_TIMER;

    /* GICv3 offsets in /arm-io are relative to its physical I/O window. */
    /* The UMI reference DTBs put the Kona global clock controller at 1 MiB. */
    const uint64_t ranges[] = {0, 0x00100000, 0x3ff00000};
    const uint64_t regs[] = {UMI26_GIC_DIST - ranges[1], 0x10000,
                             UMI26_GIC_RD - ranges[1], 0x100000};
    DTEntry io, gic;
    if (SecureDTLookupEntry(NULL, "/arm-io", &io) != kSuccess ||
        !matches(io, "ranges", ranges, sizeof(ranges)) ||
        SecureDTLookupEntry(NULL, "/arm-io/gic", &gic) != kSuccess ||
        !matches(gic, "compatible", "arm,gic-v3", sizeof("arm,gic-v3")) ||
        !matches(gic, "reg", regs, sizeof(regs))) return UMI26_BAD_GIC;
    return UMI26_OK;
}
