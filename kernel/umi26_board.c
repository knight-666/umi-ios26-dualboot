/* UMI-only diagnostic, before any board-specific MMIO is available. */
#include <pexpert/pexpert.h>
#include <pexpert/device_tree.h>
#include <pexpert/protos.h>
#include "umi26_board_api.h"
#include "board_table.h"

const umi26_board_t *
UMI26_BOARD_LOOKUP(void)
{
    DTEntry chosen;
    const void *value;
    unsigned size;
    if (UMI26_BOARD_COUNT != 1 || strcmp(UMI26_BOARDS[0].name, "umi") ||
        SecureDTLookupEntry(NULL, "/chosen", &chosen) != kSuccess ||
        SecureDTGetProperty(chosen, "darwin-board", &value, &size) != kSuccess ||
        size != sizeof("umi") || memcmp(value, "umi", size))
        return NULL;
    return &UMI26_BOARDS[0];
}
