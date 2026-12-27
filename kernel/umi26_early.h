/* Read-only initial UMI checks, after the platform expert has set up its
 * device tree and boot arguments. No register access, allocator or I/O. */
#ifndef UMI26_EARLY_H
#define UMI26_EARLY_H
#include <pexpert/boot.h>
enum umi26_result {
    UMI26_OK, UMI26_BAD_ABI, UMI26_BAD_BOARD, UMI26_BAD_PSCI,
    UMI26_BAD_RAM, UMI26_BAD_DISPLAY, UMI26_BAD_CPU, UMI26_BAD_GIC, UMI26_BAD_TIMER
};
enum umi26_result umi26_check_early(const boot_args *args);
#endif
