/* Entry for the CPU emulator only. Each case starts in a fresh instance. */
#include <pexpert/device_tree.h>
#include "umi26_early.h"

extern void *make_fixture(unsigned test);
extern void *fixture_tree(unsigned *size);

int umi26_run(unsigned test)
{
    boot_args *args = make_fixture(test);
    PE_state.bootArgs = args;
    /* No kernel page tables in Unicorn. Parse only the backing bytes.
     * The board code checks the published virtual address independently. */
    unsigned size;
    void *tree = fixture_tree(&size);
    SecureDTInit(tree, size);
    return umi26_check_early(args);
}
