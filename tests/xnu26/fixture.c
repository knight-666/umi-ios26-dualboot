/* Write the same UMI /chosen properties and boot-argument fields as the
 * patched loader into a synthetic RAM page. No phone addresses are accessed. */
#include "abi.inc"
#include "umi_platform.inc"
#define str_len strlen
#include "dt.inc"
#include "dt_int.inc"
#define print(...) ((void)0)
#include "allowed_args.inc"
#define PSCI_NOT_SUPPORTED (-1)
#define psci_call(...) (__builtin_trap(), -1)
static _Alignas(16384) uint8_t argument_page[16384];
static _Alignas(8) uint8_t tree[4096];
static unsigned tree_size;

void *fixture_tree(unsigned *size)
{
    *size = tree_size;
    return tree;
}

void *make_fixture(unsigned test)
{
    struct boot_args *ba = (void *)argument_page;
    struct platform instance = platform_umi;
    if (test == 15) instance.gic_redist += 0x10000;
    const struct platform *plat = &instance;
    uint64_t phys_base = 0x100000000ULL, win_size = 0x80000000;
    /* ZH-04 showed the span, not its physical address. Keep a synthetic base. */
    if (test >= 52) win_size = 6336ULL << 20;
    if (test == 23) phys_base += 0x4000;
    if (test == 24) win_size -= 0x4000;
    if (test == 25) phys_base = 0x9c000000, win_size = 0x10000000;
    if (test == 26) phys_base = 0xee000000, win_size = 0x10000000;
    if (test == 27) phys_base = 0xffffffff80000000ULL;
    if (test == 28) phys_base = 0xf4000000ULL;
    if (test == 29) phys_base = 0x8c000000, win_size = 0x10000000;
    const uint64_t top = phys_base + 0x4000000;
    const struct { uint64_t base, width, height, stride; } SCREEN = {
        plat->fb_base, 1080, 2340, test == 1 ? 1088 * 4 : 1080 * 4
    };
#include "fill.inc"
    const char line[] = "debug=0x8 bootcpu=7 cpus=1";
    memcpy(ba->commandLine, line, sizeof(line));
    if (test >= 52 && test != 56) {
        const char normal[] = "-v bootcpu=7 cpus=1";
        memcpy(ba->commandLine, normal, sizeof(normal));
        if (test == 53) ba->commandLine[11] = '0';
    }
    struct dt_writer w = {.base = tree, .cur = tree, .end = tree + sizeof(tree)};
    dt_begin(&w, "device-tree");
    dt_begin(&w, "chosen");
    dt_prop_u64(&w, "dram-base", phys_base);
    dt_prop_u64(&w, "dram-size", test == 6 ? win_size - 1 : win_size);
    if (test == 3) dt_prop_str(&w, "hakios-board", "umi");
    else if (test == 4) {
        dt_prop_str(&w, "hakios-board", "umi");
        dt_prop_str(&w, "darwin-board", "cas");
    } else {
#include "publish.inc"
    }
    dt_prop_str(&w, "psci-method", (plat->psci_hvc || test == 5) ? "hvc" : "smc");
    dt_end(&w);
    const int more_cores = 1; /* upstream flag is set by any cpus=, even cpus=1 */
    const uint64_t umi_menu_run_deadline = 1, this_mpidr = test == 54 ? 0x700 : 0;
    const uint64_t kernel_mpidr = (uint64_t)(test == 13 ? 6 : test == 53 ? 0 : 7) << plat->core_shift;
#include "supervisor.inc"
    if (test >= 52 && !umi26_args_ok(ba->commandLine)) {
        if (test == 53) __builtin_trap(); /* supervisor must reject it first */
        return NULL;
    }
    /* From the matching stock Kona DTBs. The loader reads CNTFRQ_EL0 live. */
    const uint64_t cntfrq = test == 16 ? 0 : (test == 18 ? 24000000 : 19200000);
    uint64_t ranges[3] = {0, plat->io_base, plat->io_size};
    if (test == 17) ranges[1] += 16;
    if (test == 35) {
        instance.io_base = ranges[1] = 0x00400000;
        instance.io_size = ranges[2] = 0x3fc00000;
    }
    if (test == 36) instance.io_base = 0x00400000; /* stale offsets under new ranges */
#include "cores.inc"
    if (test == 14) cpu_mpidr[cpu_count++] = 0x600;
#include "cpu_nodes.inc"
    if (test == 38 || test == 42 || test >= 52) {
        dt_begin(&w, "baseband");
        dt_prop_str(&w, "compatible", "qcom,ext-sdx55m");
        dt_prop_str(&w, "model", "Qualcomm SDX55");
        dt_prop_u32(&w, "vendor-id", 0x17cb);
        dt_prop_u32(&w, "device-id", 0x0306);
        if (test == 42) dt_prop_u32(&w, "reg", 1);
        dt_end(&w);
    }
#include "gic.inc"
    if (test == 39 || test == 40) {
        dt_begin(&w, test == 39 ? "sart" : "ufs");
        dt_end(&w);
    }
    if (test == 41) {
#include "gic.inc"
    }
    dt_end(&w);
    if (test == 51) {
        dt_begin(&w, "sart");
        dt_end(&w);
    }
    dt_end(&w);
    if (w.depth || w.overflow) __builtin_trap();
    const uint64_t dt_pa = top - PAGE_SIZE_MAX - 0x10000;
    const uint64_t slide = phys_base - KERNEL_VIRT_BASE;
    const uint32_t dt_len = tree_size = w.cur - tree;
#include "publish_tree.inc"
    if (test == 2) ba->version = 1;
    if (test == 7) ba->video.v_rowBytes = 1024;
    if (test == 8) ba->commandLine[sizeof(line)-2] = '4';
    if (test == 9) ba->memSizeActual = 0;
    if (test == 10) memset(ba->commandLine, 'x', sizeof(ba->commandLine));
    if (test == 11) ba->video.v_baseAddr = 0x9e3ffffc;
    if (test == 12) ba->commandLine[0] = 0;
    if (test == 19) ba->deviceTreeP = dt_pa;
    if (test == 20) ba->deviceTreeP += 0x4000;
    if (test == 21) ba->deviceTreeLength = 0x10004;
    if (test == 22) ba->topOfKernelData += 4;
    if (test == 30) ba->virtBase -= 0x4000, ba->deviceTreeP -= 0x4000;
    if (test == 31) ba->deviceTreeLength -= 1;
    if (test == 32) ba->topOfKernelData = phys_base + 0x4000;
    if (test == 33) ba->deviceTreeLength = 0;
    if (test == 34) ba->deviceTreeP = UINT64_MAX;
    if (test == 55) ba->memSize = ba->memSizeActual = win_size;
    return ba;
}
