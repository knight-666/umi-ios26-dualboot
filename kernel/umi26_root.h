/* Disposable, single-XNU-CPU QEMU instance. Exercise BSD subsystems as
 * independent units, never enter bsd_init or resume the bootstrap thread. */
#if !defined(UMI26_QEMU_PAIRED) || !defined(UMI26_APFS_FIXTURE) || !defined(UMI26_ROOT_PROBE)
#error "Root test requires a paired APFS volume"
#endif
#include <sys/kauth.h>
#include <sys/filedesc.h>
#include <sys/proc_internal.h>
#include <sys/proc_ro.h>
#include <kern/task.h>
#include <sys/systm.h>
extern void throttle_init(void);
extern void bsd_bufferinit(void);
extern int (*mountroot)(void);
extern int desiredvnodes;

static vfstable_t root_table;
static mount_t disk_mount;
#ifdef UMI26_LARGE_TREE
#define ROOT_INDEX UMI26_TREE_ROOT
#define ROOT_LIMIT UMI26_TREE_LIMIT
static vnode_t root_nodes[UMI26_TREE_LIMIT];
#else
#define ROOT_INDEX UMI26_ROOT
#define ROOT_LIMIT (UMI26_FILE + tree.count)
static vnode_t root_nodes[UMI26_FILE + 2];
#endif
static int (**root_ops)(void *);
static unsigned root_started, root_attempts, root_accepted;
static char root_path[] = "/";
/* Each vnode retains its own stable slot, even when the shared read
 * cache contains a different file. */
static unsigned root_id(vnode_t vp)
{
    if (!vp || vnode_mount(vp) != disk_mount) return 0;
    for (unsigned id = ROOT_INDEX; id < ROOT_LIMIT; ++id)
        if (vp == root_nodes[id] && vnode_fsnode(vp) == &root_nodes[id]) return id;
    return 0;
}

static unsigned root_size(unsigned id)
{
#ifdef UMI26_LARGE_TREE
    return tree.catalog.items[id].state == 6 ? UMI26_TREE_BYTES : 0;
#else
    return id >= UMI26_FILE ? tree.files[id - UMI26_FILE].size : 0;
#endif
}

__attribute__((noinline)) int
umi26_volume_root_init(void)
{
    if (rootvp || rootvnode || mountroot || rootdev || dev_root ||
        vfs_opv_numops || !TAILQ_EMPTY(&mountlist)) return 0;
    throttle_init();
    kauth_init();
    /* The MAC lookup preflight needs the process credential in its normal
     * read-only zone. Reuse XNU's boot identity. Never replace a live one. */
    if (!kernproc || current_proc() != kernproc || kernproc->p_proc_ro ||
        current_task() != kernel_task) return 0;
    kauth_cred_t boot_cred = vfs_context_ucred(vfs_context_kernel());
    if (!IS_VALID_CRED(boot_cred)) return 0;
    struct proc_ro_data process_data = {0};
    struct task_ro_data task_data = {0};
    kauth_cred_set(&process_data.p_ucred.__smr_ptr, boot_cred);
    kernproc->p_proc_ro = proc_ro_alloc(kernproc, &process_data, kernel_task, &task_data);
    if (proc_get_ro(kernproc) != kernproc->p_proc_ro) return 0;
    fdt_init(kernproc);
    bsd_bufferinit();
    if (desiredvnodes <= 0) return 0;
    vfsinit();
    return dev_root && vfs_opv_numops > 0 && TAILQ_EMPTY(&mountlist);
}

static int root_mount_fs(mount_t mp, vnode_t dev, user_addr_t args, vfs_context_t ctx)
{
    ++root_attempts;
    if (root_attempts != 1 || !mp || mp->mnt_vtable != root_table || !dev ||
        dev != rootvp || dev != mp->mnt_devvp || !vnode_isblk(dev) ||
        vnode_specrdev(dev) != run.dev || rootdev != run.dev || args ||
        ctx != vfs_context_kernel() || !run.opened || vfs_fsprivate(mp) ||
        logical_size != UMI26_BLOCK_SIZE || geometry_changes != 2 ||
        (vfs_flags(mp) & (MNT_ROOTFS | MNT_LOCAL | MNT_RDONLY)) !=
        (MNT_ROOTFS | MNT_LOCAL | MNT_RDONLY)) return EINVAL;
    volume.status = fixture_mount(&tree, umi26_volume_read_sector);
    if (volume.status) return EIO;
    vfs_setfsprivate(mp, &tree);
    vfs_getnewfsid(mp);
    disk_mount = mp;
    return 0;
}

static int root_start_fs(mount_t mp, int flags, vfs_context_t ctx)
{
    if (flags || mp != disk_mount || ctx != vfs_context_kernel() ||
        vfs_fsprivate(mp) != &tree) return EINVAL;
    ++root_started;
    return 0;
}

/* Keep a use reference for each cached node. For the large tree each
 * regular file is retired after use. Directories live until VM shutdown.
 * Each successful root or lookup returns a separate I/O reference. */
static int root_node(unsigned id, vnode_t *out)
{
    *out = NULL;
    if (id < ROOT_INDEX || id >= ROOT_LIMIT || !disk_mount) return EINVAL;
#ifdef UMI26_LARGE_TREE
    if (tree.catalog.items[id].state != 2 && tree.catalog.items[id].state != 6) return EINVAL;
#endif
    vnode_t node = root_nodes[id];
    int rc;
    if (node) {
        rc = vnode_getwithref(node);
        if (rc) return rc;
    } else {
        struct vnode_fsparam params = {
            .vnfs_mp = disk_mount, .vnfs_vtype = root_size(id) ? VREG : VDIR,
            .vnfs_str = "umi26fs", .vnfs_fsnode = &root_nodes[id], .vnfs_vops = root_ops,
            .vnfs_markroot = id == ROOT_INDEX,
            .vnfs_filesize = root_size(id),
            .vnfs_flags = VNFS_NOCACHE | VNFS_CANTCACHE
        };
        rc = vnode_create(VNCREATE_FLAVOR, VCREATESIZE, &params, &node);
        if (rc) return rc;
        if ((rc = vnode_ref(node))) {
            vnode_put(node);
            return rc;
        }
        root_nodes[id] = node;
    }
    if (root_id(node) != id || !!vnode_isvroot(node) != (id == ROOT_INDEX) ||
        (root_size(id) ? !vnode_isreg(node) : !vnode_isdir(node))) {
        vnode_put(node);
        return EIO;
    }
    *out = node;
    return 0;
}

static int root_get_fs(mount_t mp, vnode_t *out, vfs_context_t ctx)
{
    if (mp != disk_mount || ctx != vfs_context_kernel() || vfs_fsprivate(mp) != &tree)
        return EINVAL;
    return root_node(ROOT_INDEX, out);
}

static int root_lookup_fs(void *raw)
{
    struct vnop_lookup_args *a = raw;
    struct componentname *cn = a->a_cnp;
    *a->a_vpp = NULL;
    if (a->a_desc != &vnop_lookup_desc || a->a_context != vfs_context_kernel() ||
        !cn || cn->cn_nameiop != LOOKUP || cn->cn_namelen <= 0) return EINVAL;
    unsigned parent = root_id(a->a_dvp);
    if (!parent || root_size(parent)) return ENOTDIR;
    unsigned id;
    int rc = fixture_lookup(&tree, parent, cn->cn_nameptr, cn->cn_namelen, &id);
    if (rc) return rc == 16 ? ENOENT : EIO;
#ifndef UMI26_LARGE_TREE
    if (id == UMI26_FILE) {
        if (!tree.opened || tree.opened > tree.count) return EIO;
        id += tree.opened - 1;
    }
#endif
    return root_node(id, a->a_vpp);
}

static int root_getattr_fs(void *raw)
{
    struct vnop_getattr_args *a = raw;
    struct vnode_attr *va = a->a_vap;
    vnode_t vp = a->a_vp;
    if (!va || !vp || vnode_mount(vp) != disk_mount) return EINVAL;
    unsigned id = root_id(vp);
    if (!id) return ENOENT;
    /* Directories are owner-only. The program preserves its verified mode. */
    VATTR_RETURN(va, va_type, vnode_vtype(vp));
#ifdef UMI26_INIT_PROBE
    VATTR_RETURN(va, va_mode, root_size(id) ? 0755 : 0500);
#else
    VATTR_RETURN(va, va_mode, root_size(id) ? 0400 : 0500);
#endif
    VATTR_RETURN(va, va_uid, 0);
    VATTR_RETURN(va, va_gid, 0);
    VATTR_RETURN(va, va_flags, 0);
    VATTR_RETURN(va, va_fileid, id);
    VATTR_RETURN(va, va_data_size, root_size(id));
    return 0;
}

static struct vfsops root_vfs_ops = {
    .vfs_mount = root_mount_fs, .vfs_start = root_start_fs, .vfs_root = root_get_fs
};

#ifdef UMI26_LARGE_TREE
static unsigned root_retired;

static int root_inactive_fs(void *raw)
{
    struct vnop_inactive_args *a = raw;
    /* Read-only volume. There is no dirty file data to flush. */
    return a->a_desc == &vnop_inactive_desc && root_size(root_id(a->a_vp)) ? 0 : EINVAL;
}

__attribute__((noinline)) int
umi26_volume_reclaim(void *raw)
{
    struct vnop_reclaim_args *a = raw;
    unsigned id = root_id(a->a_vp);
    if (a->a_desc != &vnop_reclaim_desc || !id || !root_size(id)) return EINVAL;
    vnode_clearfsnode(a->a_vp);
    root_nodes[id] = NULL;
    ++root_retired;
    return 0;
}
#endif

static int root_register(void)
{
    static const struct vnodeopv_entry_desc entries[] = {
        {&vnop_default_desc, test_unsupported},
        {&vnop_lookup_desc, root_lookup_fs},
        {&vnop_getattr_desc, root_getattr_fs},
        {&vnop_read_desc, test_read_fs},
#ifdef UMI26_LARGE_TREE
        {&vnop_inactive_desc, root_inactive_fs},
        {&vnop_reclaim_desc, umi26_volume_reclaim},
#endif
        {NULL, NULL}
    };
    static struct vnodeopv_desc desc = {&root_ops, entries};
    static struct vnodeopv_desc *descs[] = {&desc, NULL};
    struct vfs_fsentry entry = {
        .vfe_vfsops = &root_vfs_ops, .vfe_vopcnt = 1, .vfe_opvdescs = descs,
        .vfe_fsname = "umi26fs",
        .vfe_flags = VFS_TBLTHREADSAFE | VFS_TBL64BITREADY | VFS_TBLLOCALVOL |
                     VFS_TBLCANMOUNTROOT | VFS_TBLNOTYPENUM
    };
    /* No other root candidate should be present in this pinned build. */
    for (vfstable_t p = vfsconf; p; p = p->vfc_next)
        if (p->vfc_mountroot || (p->vfc_vfsflags & VFC_VFSCANMOUNTROOT)) return 0;
    return !vfs_fsadd(&entry, &root_table) && root_table && root_ops &&
        (root_table->vfc_vfsflags & VFC_VFSCANMOUNTROOT);
}

static int root_in_list(void)
{
    mount_t by_path = vfs_getvfs_by_mntonname(root_path);
    if (!by_path) return 0;
    int ok = by_path == disk_mount && by_path->mnt_devvp == rootvp &&
        by_path->mnt_vtable == root_table && vfs_isrdonly(by_path) &&
        (vfs_flags(by_path) & MNT_ROOTFS) &&
        vfs_getvfs_with_vfsops(&vfs_statfs(by_path)->f_fsid, &root_vfs_ops) == by_path;
    mount_iterdrop(by_path);
    return ok;
}

/* namei has an explicit root for this lookup. Do not replace rootvnode
 * or a process directory before BSD has secured and published a root. */
static int test_path(char *path, vnode_t *out, vfs_context_t ctx)
{
    vnode_t root = NULL;
    *out = NULL;
    if (!path || *path != '/' || !root_in_list()) return EINVAL;
    int rc = VFS_ROOT(disk_mount, &root, ctx);
    if (rc) return rc;
    struct nameidata nd = {0};
    NDINIT(&nd, LOOKUP, OP_LOOKUP, NOFOLLOW | NOCACHE, UIO_SYSSPACE,
           CAST_USER_ADDR_T(path), ctx);
    nd.ni_rootdir = root;
    nd.ni_flag |= NAMEI_ROOTDIR | NAMEI_NOFOLLOW_ANY;
    rc = namei(&nd);
    vnode_t found = rc ? NULL : nd.ni_vp;
    nameidone(&nd);
    vnode_put(root);
    if (rc) return rc;
    if (!found || vnode_mount(found) != disk_mount) {
        if (found) vnode_put(found);
        return EIO;
    }
    *out = found;
    return 0;
}

static int volume_dispatch(void)
{
    if (!root_register() || !TAILQ_EMPTY(&mountlist) || rootvp || rootvnode || mountroot)
        return 0;
    rootdev = run.dev;
    int rc = vfs_mountroot();
    /* The device number was checked in root_mount_fs with an I/O reference. */
    if (root_attempts != 1 || !rootvp || !run.opened) return 0;
    if (rc) {
        if (rc != ENODEV || volume.mode == 2 || volume.status != 14 || disk_mount ||
            root_started || tree.sector || !TAILQ_EMPTY(&mountlist) || vfs_fsremove(root_table))
            return 0;
        root_table = NULL;
        root_ops = NULL;
        return 1;
    }
    if (volume.mode != 2 || root_started != 1 || !root_in_list() ||
        vfs_fsremove(root_table) != EBUSY) return 0;
    if (!test_paths(vfs_context_kernel())) return 0;
    root_accepted = 1;
    return 1;
}

static int root_finish(void)
{
    if (rootvnode || root_attempts != 1 || !rootvp || rootdev != run.dev) return 0;
    if (volume.mode != 2)
        return !root_accepted && !root_table && !disk_mount && TAILQ_EMPTY(&mountlist);
    if (!root_accepted || !root_in_list()) return 0;
#ifdef UMI26_LARGE_TREE
    unsigned cached = 0;
    for (unsigned id = ROOT_INDEX; id < ROOT_LIMIT; ++id) cached += !!root_nodes[id];
    return cached == 41 && root_retired == UMI26_TREE_FILES && root_nodes[ROOT_INDEX] &&
        tree.catalog.files == UMI26_TREE_FILES && volume.checked == UMI26_TREE_ROUNDS;
#else
    for (unsigned id = ROOT_INDEX; id < ROOT_LIMIT; ++id)
        if (!root_nodes[id]) return 0;
    return 1;
#endif
}
