#ifndef UMI26_TRUST_H
#define UMI26_TRUST_H

/* Presence says nothing about signature validity. Each log line is 16 bytes. */
enum umi26_service { UMI26_ABSENT, UMI26_REVISION, UMI26_NO_RUNTIME, UMI26_PRESENT };
static inline void
umi26_service_lines(char *out, enum umi26_service image, enum umi26_service integrity)
{
    static const char state[][11] = {
        "missing  \n", "check ABI\n", "no API   \n", "present  \n"
    };
    if ((unsigned)image > UMI26_PRESENT || (unsigned)integrity > UMI26_PRESENT)
        __builtin_trap();
    __builtin_memcpy(out, "IMG4  ", 6);
    __builtin_memcpy(out + 6, state[image], 10);
    __builtin_memcpy(out + 16, "AMFI  ", 6);
    __builtin_memcpy(out + 22, state[integrity], 10);
}

void umi26_trust_sample(char *log);
#endif
