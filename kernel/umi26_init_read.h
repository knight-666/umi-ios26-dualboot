/* QEMU, read-only. Check the pinned diagnostic's first-exec inputs without
 * mapping code, invoking a user entry point or changing the trust policy. */
#if !defined(UMI26_QEMU_PAIRED) || !defined(UMI26_ROOT_PROBE) || !defined(UMI26_APFS_FIXTURE)
#error "The user image read probe requires a disposable APFS root"
#endif
#include <machine/exec.h>
#include <libkern/crypto/sha2.h>

static unsigned init_be32(const uint8_t *p)
{
    return __builtin_bswap32(umi26_ap32(p));
}

/* This is a byte-integrity test for one fixture, not signer authentication.
 * clang/ld64.lld emit a single SHA-256 CodeDirectory with 4 KiB slots.
 * The XNU VM page size is independently checked at 16 KiB. */
__attribute__((noinline)) int
umi26_volume_init_pages(const uint8_t *p)
{
    const uint8_t *signature = p + 49552, *cd = signature + 24;
    if (init_be32(signature) != 0xfade0cc0 || init_be32(signature + 4) != 544 ||
        init_be32(signature + 8) != 1 || init_be32(signature + 12) ||
        init_be32(signature + 16) != 24 || init_be32(cd) != 0xfade0c02 ||
        init_be32(cd + 4) != 520 || init_be32(cd + 16) != 104 ||
        init_be32(cd + 24) || init_be32(cd + 28) != 13 ||
        init_be32(cd + 32) != 49552 || cd[36] != 32 || cd[37] != 2 || cd[39] != 12)
        return 0;
    for (unsigned slot = 0; slot < 13; ++slot) {
        SHA256_CTX ctx;
        uint8_t digest[32];
        unsigned start = slot * 4096;
        SHA256_Init(&ctx);
        SHA256_Update(&ctx, p + start, slot < 12 ? 4096 : 49552 - start);
        SHA256_Final(digest, &ctx);
        if (memcmp(digest, cd + 104 + slot * 32, 32)) return 0;
    }
    return 1;
}

__attribute__((noinline)) int
umi26_volume_init_read(vnode_t vp, vfs_context_t ctx)
{
    uint8_t *p = volume.file + PAD;
    if (PAGE_SIZE != 16384 || root_size(root_id(vp)) != UMI26_INIT_LENGTH) return 0;
    for (unsigned pos = 0; pos < UMI26_INIT_LENGTH; pos += 16384) {
        int resid = 0;
        unsigned remaining = UMI26_INIT_LENGTH - pos;
        unsigned size = remaining < 16384 ? remaining : 16384;
        if (vn_rdwr(UIO_READ, vp, (caddr_t)(p + pos), size, pos,
                    UIO_SYSSPACE, IO_NODELOCKED, vfs_context_ucred(ctx), &resid,
                    vfs_context_proc(ctx)) || resid) return 0;
        volume.length += size;
        if (!pos && (umi26_ap32(p) != 0xfeedfacf || umi26_ap32(p + 4) != 0x0100000c ||
            umi26_ap32(p + 8) || umi26_ap32(p + 12) != 2 ||
            grade_binary((cpu_type_t)umi26_ap32(p + 4), 0, 0, false) <= 0)) return 0;
    }
    if (!umi26_volume_init_pages(p)) return 0;
    /* A change in the private read buffer must invalidate the page.
     * Restore it, and require all pages to pass again before handoff. */
    p[16384] ^= 1;
    int rejected = !umi26_volume_init_pages(p);
    p[16384] ^= 1;
    return rejected && umi26_volume_init_pages(p);
}

static int test_paths(vfs_context_t ctx)
{
    vnode_t node = NULL;
    char missing[] = "/sbin/launchd", own[] = "/sbin/umi-init";
    if (test_path(missing, &node, ctx) != ENOENT || node || test_path(own, &node, ctx))
        return 0;
    int ok = umi26_volume_init_read(node, ctx);
    return !vnode_put(node) && ok;
}
