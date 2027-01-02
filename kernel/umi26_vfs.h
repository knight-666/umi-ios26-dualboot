/* QEMU-only dispatch test. The default private mount/vnode records live for this
 * boot only. They never enter the system mount list, name cache, vnode
 * allocator or reference-counting APIs. No namei or user credential checks. */
#if !defined(UMI26_VOLUME_PROBE) || !defined(UMI26_QEMU_PAIRED)
#error "VFS dispatch is only for the paired test"
#endif

extern int vfs_opv_numops;
#ifdef UMI26_APFS_FIXTURE
static struct umi26_apfs tree;
#ifdef UMI26_LARGE_TREE
#define fixture_mount umi26_tree_mount
#define fixture_lookup umi26_tree_lookup
#else
#define fixture_mount umi26_apfs_mount
#define fixture_lookup umi26_apfs_lookup
#define fixture_range umi26_apfs_range
#define fixture_unmount umi26_apfs_unmount
#endif
#else
static struct umi26_fat tree;
#define fixture_mount umi26_fat_mount
#define fixture_lookup umi26_fat_lookup
#define fixture_range umi26_fat_range
#define fixture_unmount umi26_fat_unmount
#endif
#ifdef UMI26_ROOT_PROBE
static int test_paths(vfs_context_t ctx);
static int test_read_fs(void *);
static int test_unsupported(void *);
#include "umi26_root.h"
#define FIXTURE_FILE root_nodes[UMI26_FILE]
#else
#define FIXTURE_FILE (&test_file)
static struct mount test_mount;
static struct vnode test_root, test_dir, test_file;
static int (*test_ops[128])(void *);

static int test_mount_fs(mount_t mp, vnode_t dev, user_addr_t args, vfs_context_t ctx)
{
    if (mp != &test_mount || dev || args || ctx != vfs_context_kernel()) return EINVAL;
    if (!vfs_isrdonly(mp)) return EROFS;
    if (vfs_fsprivate(mp)) return EBUSY;
    volume.status = fixture_mount(&tree, umi26_volume_read_sector);
    if (volume.status) return EIO;
    vfs_setfsprivate(mp, &tree);
    return 0;
}

static int test_unmount_fs(mount_t mp, int flags, vfs_context_t ctx)
{
    if (flags || ctx != vfs_context_kernel() || vfs_fsprivate(mp) != &tree) return EINVAL;
    vfs_setfsprivate(mp, NULL);
    fixture_unmount(&tree);
    return 0;
}

static int test_root_fs(mount_t mp, vnode_t *out, vfs_context_t ctx)
{
    *out = NULL;
    if (ctx != vfs_context_kernel() || vfs_fsprivate(mp) != &tree) return ENXIO;
    *out = &test_root;
    return 0;
}

static int test_lookup_fs(void *raw)
{
    struct vnop_lookup_args *a = raw;
    struct componentname *cn = a->a_cnp;
    *a->a_vpp = NULL;
    if (a->a_desc != &vnop_lookup_desc || !cn || cn->cn_namelen <= 0 ||
        a->a_context != vfs_context_kernel() || cn->cn_nameiop != LOOKUP) return EINVAL;
    if (vfs_fsprivate(a->a_dvp->v_mount) != &tree) return ENXIO;
    if (a->a_dvp != &test_root && a->a_dvp != &test_dir) return ENOTDIR;
    unsigned node;
    int rc = fixture_lookup(&tree, a->a_dvp == &test_root ? UMI26_ROOT : UMI26_DIR,
                              cn->cn_nameptr, cn->cn_namelen, &node);
    if (rc == 16) return ENOENT;
    if (rc == 10) return EINVAL;
    if (rc) {
        volume.status = rc;
        return rc == 9 ? ELOOP : EIO;
    }
    *a->a_vpp = node == UMI26_DIR ? &test_dir : &test_file;
    return 0;
}

#endif

static int test_read_fs(void *raw)
{
    struct vnop_read_args *a = raw;
    uio_t u = a->a_uio;
#ifdef UMI26_INIT_PROBE
    /* vn_rdwr constructs a per-thread VFS context from the supplied credential. */
    if (!a->a_context || a->a_context->vc_thread != current_thread() ||
        vfs_context_ucred(a->a_context) != vfs_context_ucred(vfs_context_kernel())) return EINVAL;
#else
    if (a->a_context != vfs_context_kernel()) return EINVAL;
#endif
    if (a->a_desc != &vnop_read_desc ||
        !u || uio_isuserspace(u) || uio_rw(u) != UIO_READ ||
        uio_offset(u) < 0 || uio_resid(u) < 0) return EINVAL;
#ifdef UMI26_ROOT_PROBE
    unsigned id = root_id(a->a_vp);
    if (!id || !root_size(id)) return EINVAL;
#ifndef UMI26_LARGE_TREE
    unsigned slot = id - UMI26_FILE + 1;
    if (tree.opened != slot) {
        tree.loaded = 0;
        tree.opened = slot;
    }
#endif
#else
    if (a->a_vp != FIXTURE_FILE) return EINVAL;
#endif
    if (vfs_fsprivate(a->a_vp->v_mount) != &tree) return ENXIO;
    const uint8_t *src;
    unsigned n;
#ifdef UMI26_LARGE_TREE
    int rc = umi26_tree_range(&tree, id, uio_offset(u), uio_resid(u), &src, &n);
#else
    int rc = fixture_range(&tree, uio_offset(u), uio_resid(u), &src, &n);
#endif
    if (rc) {
        volume.status = rc;
        return EIO;
    }
    return n ? uiomove((const char *)src, (int)n, u) : 0;
}

static int test_unsupported(void *raw)
{
    (void)raw;
    return ENOTSUP;
}

#ifndef UMI26_ROOT_PROBE
/* Private absolute path, bounded components. VFS_ROOT resolves the mount,
 * VNOP_LOOKUP resolves each name. The disk reader never receives a path. */
static int test_path(char *path, vnode_t *out, vfs_context_t ctx)
{
    vnode_t node = NULL;
    *out = NULL;
    if (!path || *path++ != '/' || !*path) return EINVAL;
    int rc = VFS_ROOT(&test_mount, &node, ctx);
    if (rc) return rc;
    for (;;) {
        if (!node || node->v_type != VDIR) return ENOTDIR;
        struct componentname cn = { .cn_nameiop = LOOKUP, .cn_nameptr = path };
        while (*path && *path != '/') {
            if (++cn.cn_namelen > 12) return ENAMETOOLONG;
            ++path;
        }
        if (!cn.cn_namelen) return EINVAL;
        if (!*path) cn.cn_flags |= ISLASTCN;
        vnode_t child = NULL;
        rc = VNOP_LOOKUP(node, &child, &cn, ctx);
        if (rc) return child ? EIO : rc;
        if (!child || child->v_mount != &test_mount) return EIO;
        node = child;
        if (!*path) break;
        ++path;
    }
    *out = node;
    return 0;
}

#endif

#ifdef UMI26_INIT_PROBE
#include "umi26_init_read.h"
#elif defined(UMI26_LARGE_TREE)
/* Three VNOP_READ calls per file, including an EOF probe. */
static int tree_read_part(vnode_t vp, unsigned sample, unsigned offset, unsigned want,
                          unsigned expected, vfs_context_t ctx)
{
    UIO_STACKBUF(storage, 1);
    if (sample >= UMI26_TREE_BATCH || offset > UMI26_TREE_BYTES || want > UMI26_TREE_BYTES + PAD - offset ||
        expected > want) return 0;
    uio_t u = uio_createwithbuffer(1, offset, UIO_SYSSPACE, UIO_READ, storage, sizeof(storage));
    uint8_t *dst = volume.samples[sample] + PAD + offset;
    if (!u || uio_addiov(u, (user_addr_t)(uintptr_t)dst, want) || VNOP_READ(vp, u, 0, ctx) ||
        uio_resid(u) != want - expected || uio_offset(u) != offset + expected) return 0;
    volume.length += expected;
    return 1;
}

__attribute__((noinline)) int
umi26_volume_tree_paths(vfs_context_t ctx)
{
    char absent[] = "/D20", wrong[] = "/D00/DATA/F1999.TXT";
    vnode_t node;
    unsigned round = volume.ran - 1;
    if (round >= UMI26_TREE_ROUNDS) return 0;
    if (!round && (test_path(absent, &node, ctx) != ENOENT || node ||
        test_path(wrong, &node, ctx) != ENOENT || node)) return 0;
    for (unsigned i = 0; i < UMI26_TREE_BATCH; ++i) {
        unsigned file = round + i * UMI26_TREE_ROUNDS;
        char path[] = "/D00/DATA/F0000.TXT";
        path[2] = path[11] = '0' + file / 1000;
        path[3] = path[12] = '0' + file / 100 % 10;
        path[13] = '0' + file / 10 % 10;
        path[14] = '0' + file % 10;
        if (test_path(path, &node, ctx)) return 0;
        int ok = root_size(root_id(node)) == UMI26_TREE_BYTES &&
            tree_read_part(node, i, 0, 4090, 4090, ctx) &&
            tree_read_part(node, i, 4090, 426, 410, ctx) &&
            tree_read_part(node, i, 4500, 1, 0, ctx);
        /* Mark the file for reclaim while both references are still
         * held. The last I/O release must synchronously clear its slot. */
        unsigned id = root_id(node), before = root_retired;
        if (!id || !root_size(id) || vnode_recycle(node)) return 0;
        vnode_rele(node);
        if (vnode_put(node) || root_nodes[id] || root_retired != before + 1 || !ok) return 0;
    }
    return 1;
}

static int test_paths(vfs_context_t ctx)
{
    return umi26_volume_tree_paths(ctx);
}
#else
static int test_range(vnode_t node, unsigned offset, unsigned want, unsigned expected,
                      vfs_context_t ctx)
{
    UIO_STACKBUF(storage, 1);
    if (offset > UMI26_FAT_LENGTH || want > UMI26_FAT_LENGTH + PAD - offset ||
        expected > want) return 0;
    uio_t u = uio_createwithbuffer(1, offset, UIO_SYSSPACE, UIO_READ, storage, sizeof(storage));
    uint8_t *dest = volume.file;
#ifdef UMI26_ROOT_SIBLING
    if (node != FIXTURE_FILE) {
        if (offset > UMI26_AP_BLOCK || want > UMI26_AP_BLOCK - offset) return 0;
        dest = volume.sibling;
    }
#endif
    if (!u || uio_addiov(u, (user_addr_t)(uintptr_t)(dest + PAD + offset), want) ||
        VNOP_READ(node, u, 0, ctx) || uio_resid(u) != want - expected ||
        uio_offset(u) != offset + expected) return 0;
    volume.length += expected;
    return 1;
}

#ifdef UMI26_ROOT_SIBLING
/* Hold INIT's I/O reference across the lookup and full read of ALPHA.
 * Resume INIT without looking it up again. The read cache must switch. */
__attribute__((noinline)) int
umi26_root_sibling(vnode_t first, vfs_context_t ctx)
{
    char path[] = "/SYS/ALPHA.TXT";
    vnode_t other = NULL;
    if (test_path(path, &other, ctx)) return 0;
    int ok = first != other && root_id(first) == UMI26_FILE &&
        root_id(other) == UMI26_FILE + 1 && root_size(root_id(first)) == UMI26_FAT_LENGTH &&
        root_size(root_id(other)) == UMI26_AP_BLOCK &&
        test_range(other, 0, UMI26_AP_BLOCK, UMI26_AP_BLOCK, ctx);
    return !vnode_put(other) && ok;
}
#endif

static int test_paths(vfs_context_t ctx)
{
    vnode_t node;
#ifdef UMI26_SECOND_TREE
    char wrong_dir[] = "/INIT", missing[] = "/SYS/MISSING.TXT";
    char valid[] = "/SYS/INIT";
#else
    char wrong_dir[] = "/UMI26.TXT", missing[] = "/BOOT/MISSING.TXT";
#ifdef UMI26_APFS_FIXTURE
    char valid[] = "/BOOT/UMI26.TXT";
#else
    char valid[] = "/boot/UMI26.TXT";
#endif
#endif
    if (test_path(wrong_dir, &node, ctx) != ENOENT || node ||
        test_path(missing, &node, ctx) != ENOENT || node) return 0;
    int rc = test_path(valid, &node, ctx);
    if (volume.mode == 9) return rc == ELOOP && !node && volume.status == 9;
    if (rc || node != FIXTURE_FILE) return 0;
    /* Start the second read six bytes before a filesystem block
     * boundary. It must leave 16 bytes of residual, then return EOF. */
    int ok = test_range(node, 0, 4090, 4090, ctx)
#ifdef UMI26_ROOT_SIBLING
        && umi26_root_sibling(node, ctx)
#endif
        && test_range(node, 4090, 926, 910, ctx)
        && test_range(node, 5000, 1, 0, ctx);
#ifdef UMI26_ROOT_PROBE
    if (vnode_put(node)) return 0;
#endif
    return ok;
}

#endif /* UMI26_LARGE_TREE */

#ifndef UMI26_ROOT_PROBE
static int volume_dispatch(void)
{
    static const struct vfsops ops = {
        .vfs_mount = test_mount_fs, .vfs_unmount = test_unmount_fs, .vfs_root = test_root_fs
    };
    static struct vfstable table = { .vfc_vfsops = &ops, .vfc_vfsflags = VFC_VFS64BITREADY };
    /* This early profile ends before bsd_init. Use XNU's descriptor
     * numbering exactly once and never reinitialize a running VFS. */
    if (vfs_opv_numops) return 0;
    vfs_op_init();
    unsigned count = vfs_opv_numops;
    unsigned lookup = vnop_lookup_desc.vdesc_offset, read = vnop_read_desc.vdesc_offset;
    if (count > sizeof(test_ops) / sizeof(test_ops[0]) || !lookup || !read ||
        lookup == read || lookup >= count || read >= count) return 0;
    for (unsigned i = 0; i < count; ++i) test_ops[i] = test_unsupported;
    test_ops[lookup] = test_lookup_fs;
    test_ops[read] = test_read_fs;
    test_root.v_op = test_dir.v_op = test_file.v_op = test_ops;
    test_root.v_mount = test_dir.v_mount = test_file.v_mount = &test_mount;
    test_root.v_type = test_dir.v_type = VDIR;
    test_file.v_type = VREG;
    test_root.v_flag = VROOT;
    test_mount.mnt_op = &ops;
    test_mount.mnt_vtable = &table;
    test_mount.mnt_flag = MNT_RDONLY | MNT_LOCAL;
    mount_lock_init(&test_mount);
    vfs_context_t ctx = vfs_context_kernel();
    int rc = VFS_MOUNT(&test_mount, NULL, 0, ctx);
#ifdef UMI26_APFS_FIXTURE
    int ok = rc == EIO && (volume.mode == 8 || volume.mode == 9) && volume.status == 14;
#else
    int ok = rc == EIO && volume.mode == 8 && volume.status == 8;
#endif
    if (!rc) {
        ok = test_paths(ctx);
        if (VFS_UNMOUNT(&test_mount, 0, ctx)) ok = 0;
        vnode_t stale = &test_root;
        if (VFS_ROOT(&test_mount, &stale, ctx) != ENXIO || stale) ok = 0;
    }
    if (tree.sector || vfs_fsprivate(&test_mount)) ok = 0;
    mount_lock_destroy(&test_mount);
    return ok;
}
#endif
