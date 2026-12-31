/* Test-only firmware harness. No device drivers, network or writable disk.
 * The fresh host sample exists only in this temporary QEMU application. */
#include "efi.h"
#include "m12-config.h"
#define UMI26_M12
#define UMI26_M12_VIRT
#define READ_SYSREG(x) __builtin_arm_rsr64(#x)
#if defined(UMI26_M17) || defined(UMI26_M18)
/* Clang may lower the long EFI result label to a copy in freestanding builds. */
void *memcpy(void *out, const void *in, __SIZE_TYPE__ n)
{
    unsigned char *p = out;
    const unsigned char *src = in;
    while (n--) *p++ = *src++;
    return out;
}
#endif
extern const uint8_t test_seed[];
__asm__(".section .rdata,\"dr\"\n.globl test_seed\ntest_seed:\n.incbin \"seed.bin\"\n.text\n");
static void umi_rng_wipe(void *p, uint64_t bytes)
{
    volatile uint8_t *b = p;
    while (bytes--) *b++ = 0;
}
static efi_status umi26_seed(efi_boot_services *bs, uint8_t *p)
{
    (void)bs;
#ifdef M12_NO_RNG
    (void)p;
    return EFI_ERROR_BIT | 7;
#else
    for (unsigned i = 0; i < 256; ++i) p[i] = test_seed[i];
    return 0;
#endif
}
#if defined(M13_LOST_SAMPLE) || defined(M13_UNKNOWN_AFFINITY) || defined(M15_CORRUPT_RECORD) || defined(SCHED_CORRUPT)
static int observed_start, injected;
#endif
#ifdef UMI26_M16
static uint64_t observed_m16[8];
static int scheduler_started;
#endif
#if defined(UMI26_DISK_PROBE) != defined(M12_DISK)
#error "Disk observer and staged kernel disagree"
#endif
#if defined(UMI26_BLOCK_PROBE) != defined(M12_BLOCK)
#error "Block observer and staged kernel disagree"
#endif
#if defined(UMI26_VOLUME_PROBE) != defined(M12_VOLUME)
#error "Volume observer and staged kernel disagree"
#endif
#if defined(UMI26_DISK_PROBE) + defined(UMI26_BLOCK_PROBE) + defined(UMI26_VOLUME_PROBE) > 1
#error "Select only one storage observer"
#elif defined(UMI26_DISK_PROBE)
#if SCHED_MODE != 2 && SCHED_MODE != 5 && SCHED_MODE != 6
#error "The synthetic disk requires a virtual M18 disk trial"
#endif
#define STORAGE_RECORD M12_DISK
#define STORAGE_LABEL L"DISK"
#elif defined(UMI26_BLOCK_PROBE)
#if SCHED_MODE != 2 && SCHED_MODE != 7
#error "The block observer requires a normal or early-exit trial"
#endif
#define STORAGE_RECORD M12_BLOCK
#define STORAGE_LABEL L"BLOCK"
#elif defined(UMI26_VOLUME_PROBE)
#if SCHED_MODE != 2 && SCHED_MODE != 8 && SCHED_MODE != 9
#error "The volume observer requires a virtual M18 volume trial"
#endif
#define STORAGE_RECORD M12_VOLUME
#define STORAGE_LABEL L"VOLUME"
#endif
#ifdef STORAGE_RECORD
#if !defined(UMI26_M18) || !M12_VIRTUAL
#error "Storage observers require virtual M18"
#endif
static uint64_t storage_result[8];
static unsigned storage_running, storage_off_count;
static void observe_storage(void);
#endif
static int64_t psci_call(uint64_t op, uint64_t core, uint64_t entry, uint64_t argument)
{
#if defined(M14_MASK_TIMER) || defined(M15_MASK_THIRD) || defined(M16_LATE_CALL) || defined(SCHED_MODE)
    if (op == 0xc4000003) {
        volatile uint64_t *mode = (volatile uint64_t *)M12_SAMPLE + 7;
#ifdef SCHED_MODE
        *mode = SCHED_MODE;
#elif defined(M15_MASK_THIRD)
        *mode = 3;
#else
        *mode = 1;
#endif
        __asm__ volatile("dc cvac, %0\n\tdsb sy" :: "r"(mode) : "memory");
    }
#endif
#ifdef M12_SIMULATE_STALLED_EXIT
    if (op == 0xc4000003) {
        *(volatile uint64_t *)M12_HOLD = 1;
        __asm__ volatile("dc cvac, %0\n\tdsb sy" :: "r"((uint64_t)M12_HOLD) : "memory");
    }
#endif
    register uint64_t x0 __asm__("x0") = op, x1 __asm__("x1") = core;
    register uint64_t x2 __asm__("x2") = entry, x3 __asm__("x3") = argument;
    __asm__ volatile("hvc #0" : "+r"(x0), "+r"(x1), "+r"(x2), "+r"(x3)
        :: "x4","x5","x6","x7","x8","x9","x10","x11","x12","x13","x14","x15","x16","x17","memory");
#if defined(M13_LOST_SAMPLE) || defined(M13_UNKNOWN_AFFINITY) || defined(M15_CORRUPT_RECORD) || defined(SCHED_CORRUPT)
    /* Exercise the production watcher with a fault only after the real
     * guest CPU transferred control to XNU and actually powered off. */
    if (op == 0xc4000003 && !x0) observed_start = 1;
    if (op == 0xc4000004 && observed_start && !injected && x0 == 1) {
#ifdef SCHED_CORRUPT
        volatile uint64_t *stamp = (volatile uint64_t *)(M12_ROUNDS + 64 + 16);
        if (!*stamp) return -1;
        *stamp = 0;
        __asm__ volatile("dc cvac, %0\n\tdsb sy" :: "r"(stamp) : "memory");
        injected = 1;
#elif defined(M15_CORRUPT_RECORD)
        /* Invalidate the second vector after shutdown. Keep total count at 5. */
        volatile uint64_t *vector = (volatile uint64_t *)(M12_PULSES + 128 + 24);
        if (*vector != 27) return -1;
        *vector = 0;
        __asm__ volatile("dc cvac, %0\n\tdsb sy" :: "r"(vector) : "memory");
        injected = 1;
#else
        volatile uint64_t *sample = (volatile uint64_t *)M12_SAMPLE;
        if (*sample != 0x2144523331494d55ULL) return -1;
        injected = 1;
#ifdef M13_LOST_SAMPLE
        *sample = 0;
        __asm__ volatile("dc cvac, %0\n\tdsb sy" :: "r"(sample) : "memory");
#else
        return -1;
#endif
#endif
    }
#endif
#ifdef UMI26_M16
    if (op == 0xc4000003 && !x0) scheduler_started = 1;
    if (op == 0xc4000004 && scheduler_started && x0 == 1 && !observed_m16[0]) {
        volatile uint64_t *sample = (volatile uint64_t *)M12_SAMPLE;
        for (unsigned i = 0; i < 8; ++i) observed_m16[i] = sample[i];
    }
#endif
#ifdef STORAGE_RECORD
    /* Capture once during the production watcher's second OFF observation.
     * A later query from efi_main must never reread the released window. */
    if (op == 0xc4000003 && !x0) storage_running = 1;
    if (op == 0xc4000004 && storage_running) {
        storage_off_count = x0 == 1 ? storage_off_count + 1 : 0;
        if (storage_off_count == 2) {
            storage_running = 0;
            observe_storage();
        }
    }
#endif
    return (int64_t)x0;
}
#include "umi26_m12.h"

#ifdef STORAGE_RECORD
_Static_assert(M12_IN(STORAGE_RECORD, 128) && !(STORAGE_RECORD & 127) &&
    (STORAGE_RECORD + 64 <= M12_SAMPLE || M12_SAMPLE + 64 <= STORAGE_RECORD) &&
    (STORAGE_RECORD + 64 <= M12_ROUNDS || M12_ROUNDS + SCHED_TOTAL * 64 <= STORAGE_RECORD),
    "Invalid virtual storage result range");
static void observe_storage(void)
{
    m8_sync(STORAGE_RECORD, 64, 1);
    const volatile uint64_t *record = (const volatile uint64_t *)STORAGE_RECORD;
    for (unsigned i = 0; i < 8; ++i) storage_result[i] = record[i];
}
#endif

efi_status EFIAPI efi_main(efi_handle image, efi_system_table *st)
{
    (void)image;
#if defined(SCHED_SOAK) && (defined(UMI26_M17) || defined(UMI26_M18))
    /* The standard five-minute UEFI boot watchdog expires before the last
     * callback. Keep a bounded second guard beyond the 330 s test. */
    if (!st->bs->set_watchdog_timer ||
        EFI_ERROR(st->bs->set_watchdog_timer(360, 0, 0, NULL))) {
        st->con_out->output_string(st->con_out, L"SCHED WATCHDOG SETUP FAILED\r\n");
        st->rt->reset_system(2, 0, 0, NULL);
        return EFI_ERROR_BIT | 7;
    }
    st->con_out->output_string(st->con_out, L"SCHED WATCHDOG 360\r\n");
#endif
    umi26_m12_once(st->bs);
#ifdef STORAGE_RECORD
    storage_running = 0;
    if (!umi26_memory_result && storage_off_count != 2) umi26_memory_result = 15;
#endif
#ifdef M12_SIMULATE_STALLED_EXIT
    /* A held kernel may still use the window. Releasing it is a test failure. */
    if (m12_state() != 0 || umi26_memory_owner(st->bs, 1)) umi26_memory_result = 15;
#endif
#ifdef M13_LOST_SAMPLE
    if (!injected || m12_state() != 1 || umi26_memory_owner(st->bs, EfiConventionalMemory))
        umi26_memory_result = 15;
#elif defined(M13_UNKNOWN_AFFINITY)
    if (!injected || m12_state() != 1 || umi26_memory_owner(st->bs, 1))
        umi26_memory_result = 15;
#endif
#if defined(UMI26_M17) || defined(UMI26_M18)
#ifdef SCHED_CORRUPT
    if (!injected) umi26_memory_result = 15;
#endif
#if defined(SCHED_MODE) && SCHED_MODE == 4
    if (m12_state() != 0 || umi26_memory_owner(st->bs, 1))
        umi26_memory_result = 15;
#else
    if (m12_state() != 1 || (umi26_memory_result != 2 &&
        umi26_memory_owner(st->bs, EfiConventionalMemory))) umi26_memory_result = 15;
#endif
    char16 line[] = L"UMI26-M17=00-0-000\r\n";
#ifdef UMI26_M18
    line[8] = '8';
#endif
    line[15] += sched_count / 100;
    line[16] += sched_count / 10 % 10;
    line[17] += sched_count % 10;
    const char16 hex[] = L"0123456789ABCDEF";
    char16 detail[] = L"ROUNDS 0000000000000000 0000000000000000 0000000000000000 0000000000000000 0000000000000000\r\n";
    uint64_t fields[] = {sched_stats.end - sched_stats.first, sched_monitored,
                         sched_stats.irq, sched_stats.switches, sched_stats.max_late};
    for (unsigned j = 0; j < 5; ++j)
        for (unsigned k = 0; k < 16; ++k)
            detail[7 + 17*j + k] = hex[(fields[j] >> (4 * (15 - k))) & 15];
    st->con_out->output_string(st->con_out, detail);
#ifdef STORAGE_RECORD
    enum { label_chars = sizeof(STORAGE_LABEL) / sizeof(char16) - 1 };
    char16 storage_line[label_chars + 8 * 17 + 3];
    for (unsigned j = 0; j < label_chars; ++j) storage_line[j] = STORAGE_LABEL[j];
    unsigned pos = label_chars;
    for (unsigned j = 0; j < 8; ++j) {
        storage_line[pos++] = ' ';
        for (unsigned n = 16; n; --n)
            storage_line[pos++] = hex[(storage_result[j] >> (4 * (n - 1))) & 15];
    }
    storage_line[pos++] = '\r';
    storage_line[pos++] = '\n';
    storage_line[pos] = 0;
    st->con_out->output_string(st->con_out, storage_line);
#endif
#elif defined(UMI26_M16)
    if ((umi26_memory_result == 0 || umi26_memory_result == 26) &&
        (m12_state() != 1 || umi26_memory_owner(st->bs, EfiConventionalMemory)))
        umi26_memory_result = 15;
    char16 line[] = L"UMI26-M16=00-0-0\r\n";
    line[15] += m16_count;
    const char16 hex[] = L"0123456789ABCDEF";
    char16 detail[] = L"SCHED 00 00000000 00000000 00000000 00\r\n";
    const unsigned widths[] = {2, 8, 8, 8, 2}, fields[] = {2, 3, 4, 5, 7};
    unsigned offset = 6;
    for (unsigned j = 0; j < 5; ++j) {
        for (unsigned k = widths[j]; k; --k)
            detail[offset++] = hex[(observed_m16[fields[j]] >> (4 * (k - 1))) & 15];
        ++offset;
    }
    st->con_out->output_string(st->con_out, detail);
#elif defined(UMI26_M15)
#ifdef M15_CORRUPT_RECORD
    if (!injected) umi26_memory_result = 15;
#endif
    if ((umi26_memory_result == 0 || umi26_memory_result == 23 || umi26_memory_result == 25) &&
        (m12_state() != 1 || umi26_memory_owner(st->bs, EfiConventionalMemory)))
        umi26_memory_result = 15;
    char16 line[] = L"UMI26-M15=00-0-0\r\n";
    line[15] += m15_count;
#elif defined(UMI26_M14)
    if ((umi26_memory_result == 0 || umi26_memory_result == 23) &&
        (m12_state() != 1 || umi26_memory_owner(st->bs, EfiConventionalMemory)))
        umi26_memory_result = 15;
    char16 line[] = L"UMI26-M14=00-0-0\r\n";
    line[15] += m14_count;
#elif defined(UMI26_M13)
    const char16 hex[] = L"0123456789ABCDEF";
    char16 line[] = L"UMI26-M13=00-0-00\r\n";
    line[15] = hex[(m13_flags >> 4) & 15];
    line[16] = hex[m13_flags & 15];
#else
    char16 line[] = L"UMI26-M12=00-0\r\n";
#endif
    line[10] += umi26_memory_result / 10;
    line[11] += umi26_memory_result % 10;
    line[13] += m12_stage;
    st->con_out->output_string(st->con_out, line);
    st->rt->reset_system(2, 0, 0, NULL);
    return 0;
}
