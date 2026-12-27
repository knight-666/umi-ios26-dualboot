/* Entry for the CPU emulator only. Each case starts in a fresh instance. */
#include <pexpert/device_tree.h>
#include "umi26_early.h"
#include "board.h"
#include "board_table.h"
static bool darwin_opencore_import(struct darwin_board *b) { (void)b; return false; }
static bool darwin_uefi_import(struct darwin_board *b) { (void)b; return false; }
#include "lookup.inc"

extern void *make_fixture(unsigned test);

int umi26_run(unsigned test)
{
    boot_args *args = make_fixture(test);
    PE_state.bootArgs = args;
    SecureDTInit(args->deviceTreeP, args->deviceTreeLength);
    return umi26_check_early(args);
}
