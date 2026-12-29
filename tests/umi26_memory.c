/* These firmware mocks expose addresses only as integers. */
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
enum { EfiLoaderData=2, EfiConventionalMemory=7, AllocateAddress=2 };
typedef struct {
    uint32_t type, pad;
    uint64_t phys_start, virt_start, pages, attribute;
} efi_memory_descriptor;
typedef struct {
    uint64_t (*get_memory_map)(uint64_t *, void *, uint64_t *, uint64_t *, uint32_t *);
    uint64_t (*allocate_pages)(int, int, uint64_t, uint64_t *);
    uint64_t (*free_pages)(uint64_t, uint64_t);
#ifdef UMI26_M8_MODEL
    uint64_t (*stall)(uint64_t);
#endif
} efi_boot_services;
#include "../loader/umi26_memory.h"

enum fault { CLEAN, BAD_VERSION, TRUNCATED, BAD_STRIDE, TOO_BIG, MAP_ERROR, UNALIGNED,
             OVERFLOW, RUNTIME, HOLE, OVERLAP, SHORT, REFUSE, WRONG_ADDRESS,
             STILL_FREE, CLAIM_MAP_ERROR, FREE_ERROR, STILL_OWNED, RESTORE_MAP_ERROR };
static enum fault scenario;
static unsigned reads, requests, releases;
static uint64_t read_map(uint64_t *size, void *map, uint64_t *key, uint64_t *stride, uint32_t *ver)
{
    assert(*size == 65536);
    ++reads;
    *key = reads;
    *ver = scenario == BAD_VERSION ? 2 : 1;
    *stride = scenario == BAD_STRIDE ? 0 : 48;
    *size = scenario == TOO_BIG ? 66000 : scenario == TRUNCATED ? 95 : 96;
    if (scenario == MAP_ERROR || (reads == 2 && scenario == CLAIM_MAP_ERROR) ||
        (reads == 3 && scenario == RESTORE_MAP_ERROR)) return 1;
    efi_memory_descriptor d = {.phys_start=UMI26_TRIAL_BASE, .pages=UMI26_TRIAL_PAGES,
        .type=(reads == 2 && scenario != STILL_FREE) || (reads == 3 && scenario == STILL_OWNED)
              ? EfiLoaderData : EfiConventionalMemory};
    if (scenario == UNALIGNED) ++d.phys_start;
    if (scenario == OVERFLOW) d.pages = UINT64_MAX;
    if (scenario == RUNTIME) d.attribute = 1ULL << 63;
    if (scenario == SHORT) --d.pages;
    if (scenario == HOLE) d.pages = 0;
    memcpy(map, &d, sizeof(d));
    d = (efi_memory_descriptor){.phys_start=UMI26_TRIAL_BASE + UMI26_TRIAL_SIZE,
                               .type=1, .pages=1};
    if (scenario == OVERLAP) d.phys_start -= 4096;
    memcpy((uint8_t *)map + 48, &d, sizeof(d));
    return 0;
}
static uint64_t claim(int method, int type, uint64_t pages, uint64_t *address)
{
    assert(++requests == 1 && reads == 1 && !releases);
    assert(method == AllocateAddress && type == EfiLoaderData);
    assert(pages == 524288 && *address == 0x100000000ULL);
    if (scenario == WRONG_ADDRESS) *address += 4096;
    return scenario == REFUSE;
}
static uint64_t release(uint64_t address, uint64_t pages)
{
    assert(++releases == 1 && reads == 2 && requests == 1);
    assert(address == 0x100000000ULL && pages == 524288);
    return scenario == FREE_ERROR;
}
#ifndef UMI26_M8_MODEL
int main(void)
{
    const unsigned expected[] = {M7_OK, M7_MAP, M7_MAP, M7_MAP, M7_MAP, M7_MAP, M7_MAP,
        M7_MAP, M7_UNAVAILABLE, M7_MAP, M7_UNAVAILABLE, M7_UNAVAILABLE, M7_ALLOC,
        M7_ADDRESS, M7_OWNER, M7_OWNER, M7_FREE, M7_RESTORE, M7_RESTORE};
    efi_boot_services bs = {read_map, claim, release};
    assert(umi26_memory_test(NULL) == M7_MAP);
    for (scenario = CLEAN; scenario <= RESTORE_MAP_ERROR; ++scenario) {
        reads = requests = releases = 0;
        assert(umi26_memory_test(&bs) == expected[scenario]);
        assert(requests == (scenario == CLEAN || scenario >= REFUSE));
        assert(releases == (scenario == CLEAN || scenario >= STILL_FREE));
        assert(reads == (!releases ? 1u : scenario == FREE_ERROR ? 2u : 3u));
    }
    puts("PASS: M7 reservation, cleanup and firmware failures");
}
#endif
