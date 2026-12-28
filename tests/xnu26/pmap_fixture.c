/* Freestanding component test. Synthetic bounds only, no platform bootstrap. */
typedef unsigned long long u64;
typedef unsigned int u32;
extern u64 vm_first_phys, vm_last_phys;
extern int pmap_valid_address(u64);
extern int pmap_valid_page(u32);
extern u32 pmap_user_va_bits(void *);
extern u32 pmap_kernel_va_bits(void);
extern u64 pmap_shared_region_size_min(void *);

u64 umi26_run(u64 which, u64 first, u64 limit, u64 value)
{
    vm_first_phys = first;
    vm_last_phys = limit;
    switch (which) {
        case 0: return pmap_valid_address(value);
        case 1: return pmap_valid_page((u32)value);
        case 2: return pmap_user_va_bits((void *)0);
        case 3: return pmap_kernel_va_bits();
        case 4: return pmap_shared_region_size_min((void *)0);
        default: return ~0ULL;
    }
}
