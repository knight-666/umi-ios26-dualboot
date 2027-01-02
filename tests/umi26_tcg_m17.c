/* Optional host-side test instrument for QEMU 8.2, plugin ABI 1.
 * Count executions, never merely translations. Read no guest memory.
 * The generated table contains only addresses from the local paired build. */
#include <stdint.h>
#include <stddef.h>
#include <stdio.h>

int qemu_plugin_version = 1;
struct qemu_info;
struct qemu_plugin_tb;
struct qemu_plugin_insn;
typedef struct qemu_plugin_tb TB;
typedef struct qemu_plugin_insn Insn;
extern void qemu_plugin_register_vcpu_tb_trans_cb(uint64_t, void (*)(uint64_t, TB *));
extern void qemu_plugin_register_vcpu_insn_exec_cb(Insn *, void (*)(unsigned, void *), int, void *);
extern void qemu_plugin_register_atexit_cb(uint64_t, void (*)(uint64_t, void *), void *);
extern size_t qemu_plugin_tb_n_insns(const TB *);
extern Insn *qemu_plugin_tb_get_insn(const TB *, size_t);
extern uint64_t qemu_plugin_insn_vaddr(const Insn *);

enum { BEGIN, WORK, EXIT, SWITCH, ENTER, CANCEL, CLOCK, TRUST, BSD, PANIC,
#if TRACE_M18
       HANDOFF,
#if TRACE_DISK
       DISK_READ, DISK_CHECK,
#elif TRACE_BLOCK
       BLOCK_ADD, BLOCK_REMOVE, BLOCK_SUBMIT, BLOCK_STRATEGY, BLOCK_BIODONE,
       BLOCK_DONE, BLOCK_CHECK,
#elif TRACE_ROOT
       ROOT_LAST = HANDOFF + TRACE_ROOT,
#elif TRACE_VOLUME
       V_ADD, V_INIT, V_MAKE, V_FIND, V_RUN, V_READ, V_STRATEGY, V_BIODONE, V_DONE, V_CHECK,
       V_DROP, V_REMOVE, F_OPS, F_MOUNT, F_PRIVATE, F_ROOT, F_LOOKUP, F_READ, F_MOVE, F_UNMOUNT,
#endif
#define TRACE_LABEL "M18-TRACE"
#else
#define TRACE_LABEL "M17-TRACE"
#endif
       NPOINTS };
static struct point { const char *name; uint64_t addr; unsigned hits; } points[NPOINTS] = {
#include "targets.h"
};
static unsigned active, switched, missed;

#if TRACE_BLOCK
/* Only the first worker submits. Its synchronous raw request must complete
 * before the other worker checks it. Count-only checks miss reordering. */
static void observe_block(size_t id)
{
    static size_t next = BLOCK_SUBMIT;
    unsigned worker = points[WORK].hits;
    if (id == BLOCK_ADD) {
        if (points[BLOCK_SUBMIT].hits || points[BLOCK_REMOVE].hits) ++missed;
    } else if (id == BLOCK_REMOVE) {
        if (!points[BLOCK_CHECK].hits || next != BLOCK_SUBMIT) ++missed;
    } else if (id >= BLOCK_SUBMIT && id <= BLOCK_CHECK) {
        unsigned request = points[BLOCK_SUBMIT].hits;
        if (points[BLOCK_ADD].hits != 2 || points[BLOCK_REMOVE].hits ||
            id != next || worker != 2 * request - (id != BLOCK_CHECK)) ++missed;
        next = id == BLOCK_CHECK ? BLOCK_SUBMIT : id + 1;
    }
}
#endif

#if TRACE_ROOT
/* Keep ordering evidence in the host. Never print or read guest memory. */
static struct { unsigned worker; size_t id; } root_log[70000];
static size_t root_used;
#elif TRACE_VOLUME
static void observe_volume(size_t id)
{
    static size_t next = V_ADD;
    static unsigned last_find;
    if (id < V_ADD || id == V_FIND) return;
    unsigned worker = points[WORK].hits;
    /* Check the dispatch sequence independently from the sector callbacks.
     * The last ROOT request checks that the unmounted tree is gone. */
    static const unsigned sequence[] = {F_OPS, F_MOUNT, F_PRIVATE, F_ROOT, F_LOOKUP,
        F_ROOT, F_LOOKUP, F_LOOKUP, F_ROOT, F_LOOKUP, F_LOOKUP,
        F_READ, F_MOVE, F_READ, F_MOVE, F_READ, F_UNMOUNT, F_PRIVATE, F_ROOT};
    static unsigned step;
    if (id >= F_OPS) {
        if (step == 11 && id == F_UNMOUNT) step = 16; /* cyclic chain */
        if (step >= sizeof(sequence) / sizeof(sequence[0]) || id != sequence[step] ||
            worker != 1 || next != V_READ) ++missed;
        ++step;
        return;
    }
    if (id == V_ADD) {
        if (next != V_ADD || worker) ++missed;
        if (points[V_ADD].hits == 2) next = V_INIT;
    } else if (id == V_RUN) {
        if (next != V_FIND || worker != 1 || points[V_FIND].hits < 2) ++missed;
        next = V_READ;
    } else if (id >= V_READ && id <= V_DONE) {
        if (next != id || worker != 1) ++missed;
        if (id == V_READ) {
            unsigned request = points[V_READ].hits;
#if TRACE_APFS
            if (step != (request <= 19 ? 2u : 12u)) ++missed;
#else
            if (step != (request <= 4 ? 2u : request == 5 ? 7u : 12u)) ++missed;
#endif
            last_find = points[V_FIND].hits;
        }
        if (id == V_STRATEGY && points[V_FIND].hits <= last_find) ++missed;
        next = id == V_DONE ? V_READ : id + 1;
    } else if (id == V_CHECK) {
        unsigned requests = points[V_DONE].hits;
#if TRACE_APFS
        int failed_mount = requests == 2 || requests == 19;
#else
        int failed_mount = requests == 3;
#endif
        if (next != V_READ || worker != 2 || step != (failed_mount ? 2u : 19u)) ++missed;
        next = V_DROP;
    } else {
        if (next != id || worker != (id < V_RUN ? 0u : 2u)) ++missed;
        if (id == V_DROP) last_find = points[V_FIND].hits;
        if (id == V_REMOVE && points[V_FIND].hits <= last_find) ++missed;
        next = id + 1;
    }
}
#endif

static void observe(unsigned core, void *arg)
{
    if (core != 7) return;
    struct point *p = arg;
    size_t id = p - points;
    if (id == BEGIN) active = 1;
    if (active || (id >= TRUST && id <= PANIC)) ++p->hits;
    if (!active) return;
    if (id == SWITCH) switched = 1;
#if TRACE_M18
    /* When a blocked thread donates its stack, XNU switches threads via
     * machine_stack_handoff without entering Switch_context. */
    if (id == HANDOFF) switched = 1;
#endif
    if (id == WORK) {
        if (!switched) ++missed;
        switched = 0;
    }
#if TRACE_DISK
    /* Require read, check, read, check on the first 306 worker entries.
     * Missing, duplicated or reordered calls cannot pass just by count. */
    if (id == DISK_READ || id == DISK_CHECK) {
        unsigned n = points[DISK_READ].hits + points[DISK_CHECK].hits;
        if (n != points[WORK].hits || id != (n & 1 ? DISK_READ : DISK_CHECK)) ++missed;
    }
#elif TRACE_BLOCK
    observe_block(id);
#elif TRACE_ROOT
    if (id > HANDOFF) {
        if (root_used < sizeof(root_log) / sizeof(root_log[0])) {
            root_log[root_used].worker = points[WORK].hits;
            root_log[root_used++].id = id;
        } else ++missed;
    }
#elif TRACE_VOLUME
    observe_volume(id);
#endif
    if (id == EXIT) active = 0;
}

static void translate(uint64_t id, TB *tb)
{
    (void)id;
    for (size_t i = 0; i < qemu_plugin_tb_n_insns(tb); ++i) {
        Insn *ins = qemu_plugin_tb_get_insn(tb, i);
        uint64_t pc = qemu_plugin_insn_vaddr(ins);
        for (unsigned j = 0; j < NPOINTS; ++j)
            if (pc == points[j].addr)
                qemu_plugin_register_vcpu_insn_exec_cb(ins, observe, 0, &points[j]);
    }
}

static void done(uint64_t id, void *arg)
{
    (void)id; (void)arg;
#if TRACE_ROOT
    for (size_t i = 0; i < root_used; ++i)
        fprintf(stderr, "ROOT-ORDER %u %s\n", root_log[i].worker, points[root_log[i].id].name);
#endif
    for (unsigned i = 0; i < NPOINTS; ++i)
        fprintf(stderr, TRACE_LABEL " %s %u\n", points[i].name, points[i].hits);
    fprintf(stderr, TRACE_LABEL " missed %u\n", missed);
}

int qemu_plugin_install(uint64_t id, const struct qemu_info *info, int argc, char **argv)
{
    (void)info; (void)argc; (void)argv;
    qemu_plugin_register_vcpu_tb_trans_cb(id, translate);
    qemu_plugin_register_atexit_cb(id, done, NULL);
    return 0;
}
