/* Interim X7 query for the simulated supervisor. No raw memory, pointers,
 * commands, or phone identity. A stage alone never implies CPU_OFF. */
#ifndef UMI26_PROGRESS_H
#define UMI26_PROGRESS_H
struct umi26_progress_snapshot {
    unsigned status, stage, arrived, online_seen;
};
static struct umi26_progress_snapshot umi26_current;

static unsigned umi26_answer(const uint8_t *request, uint64_t length, uint8_t *out)
{
    static const char query[] = "getvar:umi26-progress";
    static const char reject[] = "FAILread only";
    static const char reply[] = "OKAYX7-0-0-0-0";
    const struct umi26_progress_snapshot p = umi26_current;
    unsigned valid = length == sizeof(query) - 1 && p.status <= 7 && p.stage <= 4 &&
                     p.arrived <= 1 && p.online_seen <= 1 &&
                     (p.status || (p.stage == 4 && p.arrived));
    for (unsigned i = 0; valid && i < sizeof(query) - 1; ++i)
        valid = request[i] == (uint8_t)query[i];
    if (!valid) {
        for (unsigned i = 0; i < sizeof(reject) - 1; ++i) out[i] = reject[i];
        return sizeof(reject) - 1;
    }
    for (unsigned i = 0; i < sizeof(reply) - 1; ++i) out[i] = reply[i];
    out[7] += p.status;
    out[9] += p.stage;
    out[11] += p.arrived;
    out[13] += p.online_seen;
    return sizeof(reply) - 1;
}
#endif
