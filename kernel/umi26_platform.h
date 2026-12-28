/* Read-only checks for the generic SM8250 RAM experiment. */
#ifndef UMI26_PLATFORM_H
#define UMI26_PLATFORM_H
#include "umi26_layout.h"
#include <pexpert/device_tree.h>

static inline bool
umi26_translation_ok(uint64_t el, uint64_t sctlr, uint64_t tcr,
                     uint64_t ttbr1, uint64_t root)
{
    const uint64_t required = (1ULL << 12) | (1ULL << 2) | 1; /* I, C, M */
    const uint64_t base = 0x0000fffffffffffeULL;
    return el == 4 && (sctlr & required) == required &&
        ((tcr >> 30) & 3) == 1 && !(tcr & (1ULL << 23)) && /* 16K, walks on */
        root && !(root & 0x3fff) && (ttbr1 & base) == root;
}

static inline bool
umi26_dt_value(DTEntry node, const char *name, const void *wanted, unsigned length)
{
    const void *value;
    unsigned size;
    return SecureDTGetProperty(node, name, &value, &size) == kSuccess &&
           size == length && !memcmp(value, wanted, length);
}

/* The diagnostic tree advertises the GIC and optionally a descriptive
 * SDX55 leaf. Do not accept storage, DMA resources, duplicate or nested
 * nodes. This is not a Qualcomm SMMU driver and installs no DMA mappings. */
static inline bool
umi26_ram_io_ok(void)
{
    DTEntry bus, child, unexpected;
    OpaqueDTEntryIterator it;
    const uint64_t ranges[] = {0, 0x100000, 0x3ff00000};
    const uint64_t regs[] = {UMI26_GIC_DIST - ranges[1], 0x10000,
                             UMI26_GIC_RD - ranges[1], 0x100000};
    const uint32_t vendor = 0x17cb, device = 0x306;
    if (SecureDTLookupEntry(NULL, "/arm-io", &bus) != kSuccess ||
        !umi26_dt_value(bus, "device_type", "umi", 4) ||
        !umi26_dt_value(bus, "ranges", ranges, sizeof(ranges)) ||
        SecureDTLookupEntry(NULL, "/sart", &unexpected) != kError ||
        SecureDTInitEntryIterator(bus, &it) != kSuccess)
        return false;
    bool gic = false, modem = false;
    int status;
    while ((status = SecureDTIterateEntries(&it, &child)) == kSuccess) {
        if (child->nChildren) return false;
        if (!gic && child->nProperties == 4 &&
            umi26_dt_value(child, "name", "gic", 4) &&
            umi26_dt_value(child, "device_type", "interrupt-controller", 21) &&
            umi26_dt_value(child, "compatible", "arm,gic-v3", 11) &&
            umi26_dt_value(child, "reg", regs, sizeof(regs))) {
            gic = true;
        } else if (!modem && child->nProperties == 5 &&
                   umi26_dt_value(child, "name", "baseband", 9) &&
                   umi26_dt_value(child, "compatible", "qcom,ext-sdx55m", 16) &&
                   umi26_dt_value(child, "model", "Qualcomm SDX55", 15) &&
                   umi26_dt_value(child, "vendor-id", &vendor, sizeof(vendor)) &&
                   umi26_dt_value(child, "device-id", &device, sizeof(device))) {
            modem = true;
        } else {
            return false;
        }
    }
    return status == kIterationDone && gic;
}
#endif
