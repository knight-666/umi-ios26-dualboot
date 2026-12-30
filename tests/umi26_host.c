/* The .inc files are selected from the pinned, staged sources in build_loader.py.
 * Run native C on a development machine. No firmware calls or kernel execution. */
#include <assert.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

#define LOADER_UMI 1
#define PAGE_SIZE_MAX 0x4000ULL
#define PAYLOAD_BASE 0xf0000000ULL
#define PAYLOAD_MAX_SIZE 0x04000000ULL
#define PAYLOAD_MAGIC 0x50554e58u
#define print(...) ((void)0)
#include "abi.inc"
#include "strings.inc"
#include "dt.inc"

#define boot_video target_video
#define boot_args target_args
#include "target.inc"
#undef boot_video
#undef boot_args
#define MATCH(field) _Static_assert(offsetof(struct boot_args, field) == \
    offsetof(struct target_args, field), #field)
MATCH(revision); MATCH(version); MATCH(virtBase); MATCH(physBase); MATCH(memSize);
MATCH(topOfKernelData); MATCH(video); MATCH(machineType); MATCH(deviceTreeP);
MATCH(deviceTreeLength); MATCH(commandLine); MATCH(bootFlags); MATCH(memSizeActual);
_Static_assert(sizeof(struct boot_args) == sizeof(struct target_args), "ABI mismatch");

static _Alignas(16) uint8_t input[17 * 1024 * 1024];
#undef PAYLOAD_BASE
#define PAYLOAD_BASE ((uintptr_t)input)
#include "payload.inc"

static void start(void)
{
    memset(input, 0, sizeof(input));
    struct payload_header *h = (void *)input;
    h->magic = PAYLOAD_MAGIC;
    h->size = sizeof(struct payload_entry); /* include the empty terminator */
}

static void add(const char *name, const char *bytes, uint32_t size)
{
    struct payload_header *h = (void *)input;
    struct payload_entry *e = (void *)(input + sizeof(*h) + h->size - sizeof(*e));
    h->size += sizeof(*e) + ((size+15) & ~15u);
    assert(sizeof(*h) + h->size <= sizeof(input) && strlen(name) < sizeof(e->name));
    strcpy(e->name, name);
    e->size = size;
    memcpy(e+1, bytes, size);
}

static uint64_t initial(void)
{
    struct payload_info pi;
#include "initial.inc"
    return 0;
}

static uint64_t umi_menu_run_deadline, reboot_after_kernel_deadline;
static const struct board { const char *name; } platform_umi = {"umi"};
static const struct board *PLAT = &platform_umi;
static int attempts;
static int run_kernel(int have_checkpoint, uint64_t checkpoint)
{
    (void)checkpoint;
    ++attempts;
    struct payload_info pi;
#include "accept.inc"
    /* The simulation ends before inspecting a real Mach-O image. */
    assert(umi_menu_run_deadline);
    return 1;
}

#include "keys.inc"
static int screen_quiet;
static unsigned pressed;
static const char *result;
static uint64_t ticks = 100;
#define CNTVCT_EL0 ticks
static uint64_t simulated_hz = 1000;
#define CNTFRQ_EL0 simulated_hz
#define READ_SYSREG(r) (r)
#define set_result(label, a, b) (result = (label))
static void flush_log(void) {}
static void umi_menu_draw(void) {}
static unsigned umi_menu_pon_apid(void) { return 1; }
static int umi_menu_buttons(unsigned *keys) { *keys = pressed; return 1; }
enum { PITCH = 1088, HEIGHT = 2340 };
static uint32_t pixels[HEIGHT][PITCH];
static struct { uint64_t base; uint32_t width, height, stride; } SCREEN;
static struct info { unsigned pixel_format; } info = {1};
static struct mode { struct info *info; } mode = {&info};
static struct gop { struct mode *mode; } gop = {&mode}, *GOP = &gop;
static unsigned draws;
static uint64_t test_level, test_affinity, test_mmfr;
#define CurrentEL test_level
#define MPIDR_EL1 test_affinity
#define ID_AA64MMFR0_EL1 test_mmfr
#define EfiConventionalMemory 7
#define EFI_ERROR(x) ((x) != 0)
typedef struct {
    uint32_t type, pad;
    uint64_t phys_start, virt_start, pages, attribute;
} efi_memory_descriptor;
static efi_memory_descriptor descriptors[3];
static unsigned map_bad, map_reads;
static int get_map(uint64_t *size, void *buf, uint64_t *key, uint64_t *stride, uint32_t *version)
{
    ++map_reads;
    assert(*size >= 144);
    *size = map_bad == 2 ? 143 : 144;
    *stride = map_bad == 3 ? 0 : 48;
    *version = map_bad == 4 ? 2 : 1;
    *key = 1;
    for (unsigned i = 0; i < 3; ++i)
        memcpy((uint8_t *)buf + i * 48, &descriptors[i], sizeof(descriptors[i]));
    return map_bad == 1;
}
static struct services { int (*get_memory_map)(uint64_t *, void *, uint64_t *, uint64_t *, uint32_t *); }
    services = {get_map}, *BS = &services;
static void clean_dcache(uint64_t start, uint64_t end)
{
    assert(start >= SCREEN.base && start < end && end <= SCREEN.base + sizeof(pixels));
    ++draws;
}
#ifdef UMI26_CORE7
#include "core7_model.h"
#endif
#include "picker.inc"

static void test_observe(void)
{
    test_level = 4;
    test_affinity = 0x80000700;
    test_mmfr = 1 << 20;
    descriptors[0] = (efi_memory_descriptor){.type=2, .phys_start=0x100000000, .pages=0x200000};
    descriptors[1] = (efi_memory_descriptor){.type=7, .phys_start=0xe0000000, .pages=0x20000};
    struct umi26_observation sample = umi26_observe();
    assert(sample.core == 7 && sample.level == 1 && sample.granule == 1 && sample.mib == 256);
    descriptors[1].phys_start = 0x98000000;
    descriptors[1].pages = 0x10000;
    assert(umi26_observe_memory() == 128);
    for (map_bad = 1; map_bad <= 4; ++map_bad) assert(umi26_observe_memory() == UMI26_UNKNOWN);
    map_bad = 0;
    descriptors[1].pages = UINT64_MAX;
    assert(umi26_observe_memory() == UMI26_UNKNOWN);
    descriptors[1].pages = 0x200000;
    descriptors[1].phys_start = 0x100000000;
    test_level = 0;
    test_affinity = 0x100000000;
    test_mmfr = 15 << 20;
    sample = umi26_observe();
    assert(sample.level == UMI26_UNKNOWN && sample.core == UMI26_UNKNOWN &&
           sample.granule == UMI26_UNKNOWN && sample.mib == 7936);
    test_mmfr = 0;
    assert(umi26_observe().granule == 0);
    test_mmfr = 2 << 20;
    test_level = 8;
    test_affinity = 0x80000000;
    umi26_snapshot = umi26_observe();
    assert(umi26_snapshot.level == 2 && umi26_snapshot.core == 0 && umi26_snapshot.granule == 2);
}

static void stable(unsigned keys)
{
    pressed = keys;
    umi_menu_poll();
    umi_menu_poll();
}

static void test_menu(void)
{
    const char line[] = "-v bootcpu=7 cpus=1";
    start();
    add("usb", "1", 2);
    add("umi-ram-menu", "1", 2);
    assert(initial() == 0);
    add("kernel", "stub", 4);
    assert(initial() != 0);
    start();
    add("kernel", "stub", 4);
    add("cmdline", line, sizeof(line));
    umi_menu.deadline = 100;
    umi_menu.ios = 1;
    umi_menu_poll();
    assert(attempts == 0 && !strcmp(result, "menu-android-timeout"));
    assert(reboot_after_kernel_deadline == 8100);

    umi_menu_select(0, 1);
    assert(attempts == 0 && !strcmp(result, "menu-android-selected"));
    umi_menu_select(1, 1);
    assert(attempts == 1 && !strcmp(result, "menu-ios-refused"));
    assert(umi_menu_run_deadline == 0 && reboot_after_kernel_deadline == 8100);

    add("umi26-abi", "umi:1024", 8);
    assert(!run_kernel(0, 0)); /* no supervised deadline */
    memset(&umi_menu, 0, sizeof(umi_menu));
    umi_menu.deadline = 2000;
    stable(UMI_PON_POWER);
    stable(0); /* held key at startup cannot select an OS */
    assert(!umi_menu.ios && umi_menu.deadline == 2000);
    stable(UMI_PON_VOLUME_DOWN);
    stable(0);
    assert(umi_menu.ios == 1);
    stable(UMI_PON_POWER);
    pressed = 0;
    umi_menu_poll();
    umi_menu_poll();
    assert(!strcmp(result, "menu-ios-running") && attempts == 3);
    assert(!umi_menu_run_deadline && !umi_menu.deadline);
    add("umi26-abi", "umi:1024", 8);
    umi_menu_select(1, 1);
    assert(!strcmp(result, "menu-ios-refused"));
    struct payload_info pi;
    start();
    add("cmdline", "bad", 3);
    assert(!parse_payload(&pi, 0));
    start();
    add("umi26-abi", "umi:0608", 8);
    assert(!parse_payload(&pi, 0));
    start();
    add("umi-ufs-driver", "x", 1);
    assert(!parse_payload(&pi, 0));
    start();
    add("kernel", "stub", 4);
    ((struct payload_header *)(void *)input)->size -= 1;
    assert(!parse_payload(&pi, 0));
}

static void test_dt(void)
{
    _Alignas(8) uint8_t buf[256] = {0};
    struct dt_writer w = {.base = buf, .cur = buf, .end = buf + sizeof(buf)};
    const struct board *plat = &platform_umi;
    dt_begin(&w, "chosen");
#include "publish.inc"
    dt_end(&w);
    assert(!w.overflow && !w.depth && w.cur == buf + 132);
    /* Node header (8), name property (36 + 8), two board properties (36 + 4 each). */
    assert(!memcmp(buf+52, "hakios-board", 13) && !memcmp(buf+88, "umi", 4));
    assert(!memcmp(buf+92, "darwin-board", 13) && !memcmp(buf+128, "umi", 4));
    w.cur = buf;
    w.end = buf + 131;
    dt_begin(&w, "chosen");
#include "publish.inc"
    dt_end(&w);
    assert(w.overflow);
}

static void test_bounds(void)
{
    const uint64_t fb = UMI26_DISPLAY_BASE, bytes = 1080ULL * 2340 * 4;
    assert(umi26_display_ok(fb, bytes, 1080, 2340, 1080, 1));
    assert(umi26_display_ok(fb, 1088ULL*2340*4, 1080, 2340, 1088, 0));
    assert(!umi26_display_ok(fb, bytes-1, 1080, 2340, 1080, 1));
    assert(!umi26_display_ok(fb, bytes, 1080, 2400, 1080, 1));
    assert(!umi26_display_ok(fb, bytes, 1080, 2340, 1079, 1));
    assert(!umi26_display_ok(fb, bytes, 1080, 2340, 1080, 3));
    assert(!umi26_display_ok(fb, UINT64_MAX, 1080, 2340, UINT32_MAX, 0));
    assert(!umi26_display_ok(fb+UMI26_DISPLAY_BYTES-4, bytes, 1080, 2340, 1080, 1));
    const uint64_t base = 0x100000000ULL, size = 0x80000000ULL;
    uint64_t end = base + size - UMI26_LOG_BYTES - 0x4000000ULL;
    assert(umi26_window_ok(base, size, end));
    const uint64_t tree = UMI26_VIRT_BASE + end - base - 0x14000ULL;
    const uint64_t usable = size - UMI26_LOG_BYTES;
    assert(umi26_layout_ok(base, usable, end, UMI26_VIRT_BASE, tree, 0x10000));
    assert(!umi26_layout_ok(base, usable, end, UMI26_VIRT_BASE, tree, 0x10004));
    assert(!umi26_layout_ok(base, usable, end, UMI26_VIRT_BASE, tree + 4, 8));
    assert(!umi26_layout_ok(base, size, end, UMI26_VIRT_BASE, tree, 8));
    assert(!umi26_layout_ok(base, UINT64_MAX, end, UMI26_VIRT_BASE, tree, 8));
    assert(!umi26_window_ok(base, size, end + 0x4000));
    assert(!umi26_window_ok(base, size, end+1));
    assert(!umi26_window_ok(UINT64_MAX-4, size, UINT64_MAX));
    assert(!umi26_window_ok(0xb0000000, size, 0xc0000000));
    assert(!umi26_window_ok(0x90000000, 0x20000000, 0x95000000));
    assert(umi26_cmdline_fits(1020, "abc") && !umi26_cmdline_fits(1020, "abcd"));
    assert(!umi26_args_ok("bootcpu=7 cpus=1 ufs_write=1"));
    assert(!umi26_args_ok("bootcpu=7 cpus=1 cpus=1"));
    assert(!umi26_args_ok("bootcpu=0 cpus=1"));
    assert(!umi26_args_ok("bootcpu=7 cpus=1x"));
}

static void test_preview(void)
{
    SCREEN.base = (uintptr_t)pixels;
    SCREEN.width = 1080;
    SCREEN.height = HEIGHT;
    SCREEN.stride = PITCH * 4;
    const struct caption *labels[] = {
        &zh_version, &zh_title, &zh_android, &zh_current, &zh_ios, &zh_absent,
        &zh_volume, &zh_change, &zh_power, &zh_confirm, &zh_return, &zh_reason,
        &zh_timeout, &zh_restart, &zh_seconds, &zh_core, &zh_level, &zh_page, &zh_ram,
        &zh_yes, &zh_no, &zh_unknown, &zh_mib
    };
    for (unsigned i = 0; i < sizeof(labels)/sizeof(labels[0]); ++i)
        assert(umi26_label(92, 500, labels[i], 0xffffff, 0));
    for (unsigned i = 0; i < 10; ++i)
        assert(umi26_label(878, 1880, zh_digits[i], 0xffffff, 0));
    struct caption malformed = {32, 1, 1, "\xff"};
    assert(!umi26_label(0, 10, &malformed, 0xffffff, 0));
    assert(!umi26_label(1079, 500, &zh_title, 0xffffff, 0));
    assert(!umi26_label(0, 2340, &zh_title, 0xffffff, 0));
    memset(pixels, 0xa5, sizeof(pixels));
    int before = attempts;
    start();
    add("umi-ram-menu", "0", 2);
    assert(initial() != 0);
    start();
    add("umi-ram-menu", "1", 2);
    assert(initial() == 0);
    add("umi-ram-menu", "1", 2);
    assert(initial() != 0);
    umi26_preview = 1;
#ifdef UMI26_CORE7
    /* Baseline menu only. test_supervisor runs the actual diagnostic. */
    umi_menu_open();
#else
    umi26_preview_start();
#endif
    assert(umi_menu.deadline == 90100 && umi26_preview_waiting());
    assert(draws == 1 && pixels[800][100] == 0x77edc5 && pixels[1060][100] == 0x1a2937);
    assert(umi26_preview_waiting() && draws == 1);
    assert(pixels[1960][987] == 0x77edc5);
    ticks += 1000;
    assert(umi26_preview_waiting() && draws == 2 && pixels[1960][987] == 0x1a2937);
    stable(0);
    stable(UMI_PON_VOLUME_DOWN);
    stable(0);
    assert(umi26_preview_waiting() && pixels[1060][100] == 0x77edc5);
    stable(UMI_PON_POWER);
    stable(0);
    assert(!strcmp(result, "menu-preview-no-kernel") && screen_quiet);
    assert(umi26_preview_waiting() && pixels[800][100] == 0x77edc5);
    ticks = 9099;
    assert(umi26_preview_waiting());
    ticks = 9100;
    assert(!umi26_preview_waiting());
    umi_menu_open();
    umi_menu.ios = 1;
    ticks += 90000;
    assert(umi26_preview_waiting() && !strcmp(result, "menu-android-timeout"));
    ticks += 8000;
    assert(!umi26_preview_waiting() && attempts == before);
    assert(!umi_menu.ios && pixels[1960][92] == 0x1a2937);
    info.pixel_format = 0;
    umi26_rect(0, 0, 1, 1, 0x123456);
    assert(pixels[0][0] == 0x563412);
    for (unsigned y = 0; y < HEIGHT; ++y)
        for (unsigned x = SCREEN.width; x < PITCH; ++x)
            assert(pixels[y][x] == 0xa5a5a5a5);
}

static void test_packed(const char *path)
{
    FILE *f = fopen(path, "rb");
    assert(f != NULL);
    memset(input, 0, sizeof(input));
    size_t n = fread(input, 1, sizeof(input), f);
    assert(!ferror(f) && feof(f));
    fclose(f);
    const struct payload_header *h = (const void *)input;
    assert(n >= sizeof(*h) && h->size == n - sizeof(*h));
    assert(initial() == 0);
    struct payload_info pi;
    assert(parse_payload(&pi, 0) && !pi.usb_mode && pi.ram_menu);
    printf("PASS: loader accepts %zu-byte packed menu\n", n);
}

#ifdef UMI26_CORE7
static void test_supervisor(void)
{
#ifdef UMI26_FEATURES
    assert(umi26_isar1_flags(0) == 0 && umi26_isar1_flags(~(uint64_t)0) == UMI26_UNKNOWN);
    for (unsigned bit = 0; bit < 64; ++bit) {
        unsigned expected_flag = bit >= 4 && bit < 12 ? 1 : bit >= 24 && bit < 32 ? 2 : 0;
        assert(umi26_isar1_flags(1ULL << bit) == expected_flag);
    }
    assert(umi26_isar1_flags(0x01000100) == 3);
    puts("PASS: ZH-06 ISAR1 field isolation and missing reply");
#endif
    const unsigned expected[] = {C7_OK, C7_ENV, C7_BUSY, C7_QUERY_FAILED, C7_REFUSED,
        C7_TIMEOUT, C7_INVALID, C7_OFF_FAILED, C7_QUERY_FAILED, C7_INVALID,
        C7_OFF_FAILED, C7_TIMEOUT, C7_BUSY, C7_INVALID, C7_INVALID, C7_ENV, C7_ENV};
    int before = attempts;
    for (scenario = 0; scenario < sizeof(expected) / sizeof(expected[0]); scenario++) {
        launches = polls = 0;
        ticks = 123;
        simulated_hz = 19200000;
        umi26_snapshot = (struct umi26_observation){scenario == 15 ? 7 : 0, scenario == 16 ? 2 : 1, 1, 6336};
        umi26_result7 = (struct umi26_probe){C7_WAIT, UMI26_UNKNOWN, UMI26_UNKNOWN, UMI26_UNKNOWN, 0};
        umi26_reply7 = (struct umi26_reply){0};
        umi26_preview_start();
        assert(umi26_result7.status == expected[scenario]);
#ifdef UMI26_FEATURES
        assert(umi26_feature0 == (expected[scenario] == C7_ENV ? UMI26_UNKNOWN : 1u));
        assert(umi26_feature7 == (expected[scenario] == C7_OK ? 2u : UMI26_UNKNOWN));
#endif
        if (!scenario) {
            assert(umi26_result7.core == 7 && umi26_result7.level == 1 && polls == 4);
            assert(umi26_result7.granule == 1 && launches == 1);
        }
        if (expected[scenario] == C7_BUSY || expected[scenario] == C7_ENV) assert(!launches);
        if (scenario == 5 || scenario == 7 || scenario == 11) assert(polls == 2000);
        umi26_probe7();
        ticks = umi_menu.deadline;
        assert(umi26_preview_waiting() && !strcmp(result, "menu-android-timeout"));
        ticks = reboot_after_kernel_deadline;
        assert(!umi26_preview_waiting() && attempts == before);
    }
    puts("PASS: 17 PSCI supervisor scenarios, single request and Android fallback");
}
#endif

#include "watch_types.inc"
static unsigned hung_logs;

static void log_of_hung_kernel(const struct kernel_live *live, uint64_t slide)
{
    assert(live && !slide);
    ++hung_logs;
}

static void test_silence(void)
{
    struct kernel_live channel = {.magic = KERNEL_LIVE_MAGIC, .magic2 = KERNEL_LIVE_MAGIC2};
    uint64_t last_beat = 0, last_beat_at = 0, slide = 0;
    int status = 0;
    /* Simulated clock ticks here are seconds. Exercise the staged loader's own branch. */
    static const unsigned times[] = {0, 1, 11, 21, 70, 71, 72, 73, 121};
    static const unsigned beats[] = {0, 1, 2, 3, 3, 4, 5, 6, 4};
    assert(SILENCE_SECONDS == 50);
    for (unsigned i = 0; i < sizeof(times) / sizeof(*times); ++i) {
        ticks = times[i];
        channel.heartbeat = beats[i];
        int arrived = i != 6;
        const struct kernel_live *live = i == 7 ? NULL : &channel;
#define seconds_since(t) (ticks - (t))
#include "watch_poll.inc"
#undef seconds_since
        assert(last_beat == (i >= 6 ? 4 : beats[i]));
        assert(status == (ticks == 121 ? OTHER_CPU_HUNG : 0));
        assert(hung_logs == (ticks == 121));
    }
    puts("PASS: staged loader heartbeat refresh, 49/50 second boundary and hang log");
}

int main(int argc, char **argv)
{
    test_bounds();
    test_dt();
    test_menu();
    test_observe();
    unsigned before = map_reads;
    test_preview();
#ifdef UMI26_CORE7
    test_supervisor();
#endif
    assert(map_reads == before);
    test_silence();
    if (argc == 2) test_packed(argv[1]);
    printf("PASS: %zu-byte ABI, %zu-byte line, board properties, display, RAM, menu and rejection paths\n",
           sizeof(struct boot_args), sizeof(((struct boot_args *)0)->commandLine));
    return 0;
}
