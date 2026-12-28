/* Entry for the CPU emulator only. Each case starts in a fresh instance. */
#include <pexpert/device_tree.h>
#include "umi26_early.h"
#include "umi26_platform.h"

extern void *make_fixture(unsigned test);
extern void *fixture_tree(unsigned *size);

int umi26_run(unsigned test)
{
    boot_args *args = make_fixture(test);
    if (!args) return 11; /* rejected by loader before handoff */
    if (test == 52 && args->memSize != (6335ULL << 20)) return 4;
    PE_state.bootArgs = args;
    /* No kernel page tables in Unicorn. Parse only the backing bytes.
     * The board code checks the published virtual address independently. */
    unsigned size;
    void *tree = fixture_tree(&size);
    SecureDTInit(tree, size);
    int status = umi26_check_early(args);
    if (status || test < 37) return status;
    if (!umi26_ram_io_ok()) return 9;
    uint64_t tcr = 1ULL << 30, root = 0x81804000;
    if (test == 46) tcr = 2ULL << 30;
    if (test == 47) tcr |= 1ULL << 23;
    if (test == 49) root += 4096;
    if (test == 50) root = 0;
    return umi26_translation_ok(test == 43 ? 8 : 4,
                                test == 44 ? 0x1004 : test == 45 ? 1 : 0x1005, tcr,
                                (test == 48 ? root + 0x4000 : root) | (5ULL << 48) | 1,
                                root) ? 0 : 10;
}
