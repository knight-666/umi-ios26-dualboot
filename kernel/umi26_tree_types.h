/* Limits for the reproducible plaintext tree.apfs, not an on-disk ABI. */
enum {
    UMI26_TREE_ROOT = 2, UMI26_TREE_LIMIT = 2056,
    UMI26_TREE_NODES = 155, UMI26_TREE_BYTES = 4500,
    UMI26_TREE_RECORDS = 8084, UMI26_TREE_FILES = 2000,
    UMI26_TREE_BATCH = 4, UMI26_TREE_ROUNDS = UMI26_TREE_FILES / UMI26_TREE_BATCH
};

struct umi26_item {
    uint16_t parent, start, first, next;
    uint8_t length, state, children;
    char name[12];
};

struct umi26_branch {
    uint16_t index;
    uint8_t level, length;
    uint8_t first[24];
};

struct umi26_catalog {
    struct umi26_item items[UMI26_TREE_LIMIT];
    struct umi26_branch queue[UMI26_TREE_NODES];
    uint16_t physical[UMI26_TREE_NODES];
    uint8_t scheduled[UMI26_TREE_NODES], occupied[UMI26_TREE_FILES];
    unsigned pending, records, files, dirs;
    uint64_t previous;
    unsigned hash;
};
