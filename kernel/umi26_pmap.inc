/* Only for the offline UMI link experiment. The real platform APIs and
 * their ABI must be verified before a hardware build. No hardware fallback. */
#if !defined(ARM64_BOARD_CONFIG_UMI) || defined(APPLE_ARM64_ARCH_FAMILY)
#error "This adapter requires the UMI non-Apple cache implementation"
#endif

/* The unavailable platform routines remain external. In particular, the
 * kernel's call to sart_bootstrap must still fail to link without a provider. */
extern void sart_bootstrap(void);
extern void pmap_ppl_lockdown_pages(vm_address_t, vm_size_t, vm_offset_t, bool);
extern void pmap_ppl_unlockdown_pages(vm_address_t, vm_size_t, vm_offset_t, bool);

/* The implementation already exists farther down in the original pmap.c. */
static void pmap_phys_write_disable(vm_address_t);

/* On this target CleanPoC_DcacheRegion_Force directly branches to XNU's
 * barrier/clean/barrier sequence and does not change preemption or HID state.
 * The assembly loop requires a positive length. */
void
CleanPoC_DcacheRegion_Force_nopreempt_nohid(vm_offset_t va, size_t length)
{
    if (length != 0) {
        CleanPoC_DcacheRegion_Force(va, length);
    }
}

/* These values are only displayed by pmap_page_protect's panic diagnostics.
 * The PV entry encodes either the owner directly or a tagged PTE. The open
 * pt_desc_t union names only its CPU arm. Read the same pointer-sized storage
 * as an opaque owner only for an IOMMU descriptor with a documented refcount.
 * Never dereference the owner or use this path to decide access permissions. */
static inline const void *
ptep_get_iommu(const pt_entry_t *tagged)
{
    if (!tagged || !pvh_ptep_is_iommu(tagged)) {
        return NULL;
    }
    const pt_entry_t *plain = pvh_strip_ptep(tagged);
    if (!((vm_offset_t)tagged & PVH_FLAG_IOMMU_TABLE)) {
        return plain;
    }
    const pt_desc_t *ptd = ptep_get_ptd(plain);
    if (!ptd || !ptd->ptd_info) {
        return NULL;
    }
    unsigned refs = ptd->ptd_info[0].refcnt;
    if (refs != PT_DESC_IOMMU_GRANTED_REFCOUNT && refs != PT_DESC_IOMMU_ACCEPTED_REFCOUNT) {
        return NULL;
    }
    const void *owner;
    _Static_assert(sizeof(owner) == sizeof(ptd->pmap), "unexpected owner slot");
    __builtin_memcpy(&owner, &ptd->pmap, sizeof(owner));
    return owner;
}
