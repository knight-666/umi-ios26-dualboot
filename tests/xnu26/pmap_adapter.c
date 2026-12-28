/* Synthetic inputs for the diagnostic-only pointer and cache adapters.
 * This host test records calls. It never accesses a real page table. */
#include <assert.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#define ARM64_BOARD_CONFIG_UMI 1
#define PVH_FLAG_IOMMU 4UL
#define PVH_FLAG_IOMMU_TABLE (1ULL << 63)
#define PT_DESC_IOMMU_GRANTED_REFCOUNT 0x8000U
#define PT_DESC_IOMMU_ACCEPTED_REFCOUNT 0x8001U
typedef uint64_t vm_address_t, vm_size_t, vm_offset_t, pt_entry_t;
typedef struct { unsigned short refcnt; } ptd_info_t;
typedef struct { void *pmap; ptd_info_t *ptd_info; } pt_desc_t;
static pt_desc_t table;
static unsigned lookups, cleans;
static vm_offset_t clean_address;
static size_t clean_size;

static bool pvh_ptep_is_iommu(const pt_entry_t *p)
{
    return (uintptr_t)p & PVH_FLAG_IOMMU;
}
static const pt_entry_t *pvh_strip_ptep(const pt_entry_t *p)
{
    return (const pt_entry_t *)(((uintptr_t)p & ~PVH_FLAG_IOMMU) | PVH_FLAG_IOMMU_TABLE);
}
static pt_desc_t *ptep_get_ptd(const pt_entry_t *p)
{
    ++lookups;
    assert((uintptr_t)p == (PVH_FLAG_IOMMU_TABLE | 0x8000));
    return &table;
}
static void CleanPoC_DcacheRegion_Force(vm_offset_t address, size_t length)
{
    ++cleans;
    clean_address = address;
    clean_size = length;
}
#include "../../kernel/umi26_pmap.inc"

int main(void)
{
    const pt_entry_t *direct = (const pt_entry_t *)0x8004;
    const pt_entry_t *indirect = (const pt_entry_t *)(PVH_FLAG_IOMMU_TABLE | 0x8004);
    assert(!ptep_get_iommu(NULL));
    assert(!ptep_get_iommu((const pt_entry_t *)0x8000));
    assert((uintptr_t)ptep_get_iommu(direct) == (PVH_FLAG_IOMMU_TABLE | 0x8000));
    assert(lookups == 0);
    assert(!ptep_get_iommu(indirect));
    ptd_info_t info = {0};
    table.ptd_info = &info;
    table.pmap = &table;
    assert(!ptep_get_iommu(indirect));
    info.refcnt = PT_DESC_IOMMU_GRANTED_REFCOUNT;
    assert(ptep_get_iommu(indirect) == &table);
    info.refcnt = PT_DESC_IOMMU_ACCEPTED_REFCOUNT;
    assert(ptep_get_iommu(indirect) == &table);
    assert(lookups == 4);
    CleanPoC_DcacheRegion_Force_nopreempt_nohid(0x8000, 0);
    assert(!cleans);
    CleanPoC_DcacheRegion_Force_nopreempt_nohid(0x180004000, 16384);
    assert(cleans == 1 && clean_address == 0x180004000 && clean_size == 16384);
    return 0;
}
