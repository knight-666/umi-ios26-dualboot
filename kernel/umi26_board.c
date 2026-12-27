/* UMI-only diagnostic, before any board-specific MMIO is available. */
#include <pexpert/pexpert.h>
#include <pexpert/device_tree.h>
#include <pexpert/protos.h>
#include "board.h"
#include "board_table.h"

const struct darwin_board *
darwin_board(void)
{
    DTEntry chosen;
    const void *value;
    unsigned size;
    if (darwin_board_count != 1 || strcmp(darwin_boards[0].name, "umi") ||
        SecureDTLookupEntry(NULL, "/chosen", &chosen) != kSuccess ||
        SecureDTGetProperty(chosen, "darwin-board", &value, &size) != kSuccess ||
        size != sizeof("umi") || memcmp(value, "umi", size))
        return NULL;
    return &darwin_boards[0];
}
