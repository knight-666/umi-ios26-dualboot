/* Freestanding declarations for a local component test. The kernel sources
 * keep their own DT and boot_args types. Missing kernel services trap. */
#ifndef UMI26_TEST_HEADERS
#define UMI26_TEST_HEADERS
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#define __APPLE_API_PRIVATE 1
typedef uintptr_t vm_offset_t;
typedef uintptr_t vm_size_t;
typedef int boolean_t;
#define TRUE 1
#define FALSE 0
#define SECURITY_READ_ONLY_LATE(x) x
#define panic(...) __builtin_trap()
#define kalloc_type(type, flags) (__builtin_trap(), (type *)0)
#define kfree_type(type, obj) ((void)(obj), __builtin_trap())
#define os_add3_overflow(a, b, c, result) \
    (__builtin_add_overflow((a), (b), (result)) || __builtin_add_overflow(*(result), (c), (result)))
struct probe_state { void *bootArgs; };
extern struct probe_state PE_state;
char *PE_boot_args(void);
boolean_t PE_parse_boot_argn(const char *, void *, int);
int strcmp(const char *, const char *);
int strncmp(const char *, const char *, size_t);
size_t strlen(const char *);
void *memcpy(void *, const void *, size_t);
void *memset(void *, int, size_t);
int memcmp(const void *, const void *, size_t);
void *memchr(const void *, int, size_t);
#endif
