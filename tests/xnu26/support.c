/* Only the C library operations used by the isolated tests. */
struct probe_state PE_state;
/* Test runtime only. A failed compiler-generated stack check traps in Unicorn. */
uintptr_t __stack_chk_guard = 0x24173568ace92000ULL;
void __stack_chk_fail(void) { __builtin_trap(); }
void *memcpy(void *dst, const void *src, size_t n)
{
    unsigned char *p = dst;
    const unsigned char *q = src;
    while (n--) *p++ = *q++;
    return dst;
}
void *memset(void *dst, int ch, size_t n)
{
    unsigned char *p = dst;
    while (n--) *p++ = (unsigned char)ch;
    return dst;
}
void *memchr(const void *buf, int ch, size_t n)
{
    const unsigned char *p = buf;
    for (size_t i = 0; i < n; ++i)
        if (p[i] == (unsigned char)ch) return (void *)(p+i);
    return NULL;
}
int memcmp(const void *a, const void *b, size_t n)
{
    const unsigned char *p = a, *q = b;
    for (size_t i = 0; i < n; ++i)
        if (p[i] != q[i]) return p[i] - q[i];
    return 0;
}
size_t strlen(const char *s)
{
    size_t n = 0;
    while (s[n]) ++n;
    return n;
}
int strncmp(const char *a, const char *b, size_t n)
{
    for (size_t i = 0; i < n; ++i) {
        if (a[i] != b[i]) return (unsigned char)a[i] - (unsigned char)b[i];
        if (!a[i]) break;
    }
    return 0;
}
int strcmp(const char *a, const char *b) { return strncmp(a, b, SIZE_MAX); }
