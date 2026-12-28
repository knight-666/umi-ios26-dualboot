/* Use the selected board header and its own table as a pair. The two
 * upstream revisions have different layouts; never cast between them. */
#ifndef UMI26_BOARD_API_H
#define UMI26_BOARD_API_H
#include "board.h"

#if defined(_HAKIOS_BOARD_H) && !defined(_DARWIN_BOARD_H)
typedef struct hakios_board umi26_board_t;
#define UMI26_BOARD_LOOKUP hakios_board
#define UMI26_BOARD_COUNT hakios_board_count
#define UMI26_BOARDS hakios_boards
#elif defined(_DARWIN_BOARD_H) && !defined(_HAKIOS_BOARD_H)
typedef struct darwin_board umi26_board_t;
#define UMI26_BOARD_LOOKUP darwin_board
#define UMI26_BOARD_COUNT darwin_board_count
#define UMI26_BOARDS darwin_boards
#else
#error "Select exactly one supported UMI board API"
#endif
#endif
