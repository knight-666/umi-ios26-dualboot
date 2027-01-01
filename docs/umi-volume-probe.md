# 虚拟机中的只读挂载与 FAT12 路径读取

**八核 QEMU 里的 XNU 已经能从测试卷逐级找到 `/boot/UMI26.TXT`，读出全部 5,000 字节后卸载。** 测试用的是自制的 64 KiB 内存盘。挂载点和文件节点仅供本次测试使用。小米 10 真机没有运行这项测试。

## 借鉴了哪些做法

- 小米 10 标准版 umi 在[挂载时](https://github.com/EndermanV/hackios-xnu-kernel-umi/blob/eeb043a4fc41fd995aa87db2543250cc0dbde613/xnu/files/bsd/miscfs/apfs/apfs_vfsops.c#L1167-L1168)把卷的私有数据关联到挂载点，并将它标为本地只读卷。[卸载时](https://github.com/EndermanV/hackios-xnu-kernel-umi/blob/eeb043a4fc41fd995aa87db2543250cc0dbde613/xnu/files/bsd/miscfs/apfs/apfs_vfsops.c#L1344)解除关联。
- 小米 10S thyme [按父目录、名称和长度查找下一层节点](https://github.com/printlndarling/hakios-thyme/blob/c7364b09cd5414f0da9297d5c46e6a0ccfd910c7/kernel/xnu/files/bsd/miscfs/apfs/apfs_vnops.c#L310-L320)，再[用 `uiomove` 返回数据](https://github.com/printlndarling/hakios-thyme/blob/c7364b09cd5414f0da9297d5c46e6a0ccfd910c7/kernel/xnu/files/bsd/miscfs/apfs/apfs_vnops.c#L627-L653)。

本轮参考这些项目调用 XNU 接口的方式，用结构简单的 FAT12 盘验证每一步。[APFS 测试与限制](umi-apfs-probe.md)单独记录。

## 一次正常读取如何完成

1. [块驱动](../kernel/umi26_block.c)注册设备，在 devfs 内部目录创建只读节点 `umi26test0`。[每次读扇区](../kernel/umi26_volume.h)都按名称核对节点和设备号，再通过[块设备接口](umi-block-probe.md)发出读取请求。
2. [测试代码](../kernel/umi26_vfs.h)调用 XNU 的 `VFS_MOUNT`。[FAT12 读取程序](../kernel/umi26_fat12.h)检查引导扇区、两份文件分配表和根目录。检查通过后，`vfs_setfsprivate` 将卷与挂载点关联。
3. 每次查找先调用 `VFS_ROOT` 取得测试卷的根目录，再由 `VNOP_LOOKUP` 逐级找名字。`/UMI26.TXT` 和 `/BOOT/MISSING.TXT` 都应返回找不到文件的错误 `ENOENT`。随后用小写的 `boot` 找到盘上的 `BOOT` 目录，再找到其中的 `UMI26.TXT`。
4. 文件前 4,096 字节在第 2 簇，后 904 字节在第 5 簇。首次读取时先取齐这两块数据。三次 `VNOP_READ` 分别读到 4,090、910 和 0 字节。第二次请求 926 字节，跨过块边界后只剩 910 字节可读。第三次已到文件末尾，因此只有前两次调用 `uiomove` 把数据交给内核缓冲区。
5. `VFS_UNMOUNT` 解除关联。再次调用 `VFS_ROOT` 必须返回 `ENXIO`，且拿不到旧节点。另一个工作线程逐字节检查内容及缓冲区两侧的保护区。启动线程随后关闭设备、删除节点并确认设备表槽位已释放。

## 六次虚拟机测试均通过

`direct` 和 `combined` 两种链接方式各执行以下三个场景。状态 8 和 9 仅在相应的故障测试中算通过，且整个文件缓冲区必须保持原样。

| 场景 | 记录状态 | 读取扇区数 | 读盘字节数 | 交付文件字节数 |
| --- | ---: | ---: | ---: | ---: |
| 正常文件 | 0 | 7 | 28,672 | 5,000 |
| 两份分配表不一致，挂载失败 | 8 | 3 | 12,288 | 0 |
| 文件第一簇指回自己，查找返回 `ELOOP` | 9 | 5 | 20,480 | 0 |

[指令跟踪](../tests/umi26_tcg_m17.c)和[电脑端检查](../tools/probe_efi_m12.py)同时核对执行顺序与次数。每次都调用一次 `vfs_op_init` 和一次 `VFS_MOUNT`。正常和环链场景各有 4 次 `VFS_ROOT`（含卸载后检查）、5 次 `VNOP_LOOKUP`、2 次 `vfs_setfsprivate` 和 1 次 `VFS_UNMOUNT`。只有正常场景进入文件读取。挂载失败时不会继续查找或卸载。

## 独立核对

- WSL 中的 Linux 通过 loop 设备按 4,096 字节扇区挂载同一份 65,536 字节的 FAT12 镜像，选项为 `ro,nosuid,nodev,noexec`。按路径读取的两段数据、文件末尾和两个不存在的路径均符合预期。卸载后镜像哈希与挂载前一致。
- [7-Zip 提取测试](../tests/test_fat12.py)独立解出 `BOOT/UMI26.TXT`，5,000 字节全部一致。
- [主机测试](../tests/umi26_fat12.c)遍历 132 种双簇排列和对应的 132 种循环。还检查了七个扇区分别读取失败、目录损坏、名称大小写、跨块读取、缓存和卸载后失效。

## 复测

沿用[独立链接环境](ram-paired.md)，在新的目录中使用 `--paired --m18 --volume-probe` 构建平台对象，再按原流程链接。令 `VOLUME_PAIR` 指向该目录下的 `report/standalone`，以下命令都在电脑上执行。指令跟踪使用 QEMU 8.2。主机测试中独立提取文件需要 7-Zip。

```sh
for name in direct combined; do
    python3 tools/probe_efi_m12.py --umi "$UMI" --firmware "$QEMU_EFI" \
        --kernel "$VOLUME_PAIR/$name.macho" --m18 --volume-probe --trace-workers
done
python3 -m unittest discover -s tests
```

## 还缺什么

本轮在 [BSD 初始化](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/bsd/kern/bsd_init.c)前结束。测试代码自行拆分路径，使用私有的挂载点和三个文件节点。它没有把卷加入系统挂载表，没有通过 `namei` 和用户进程打开文件，也没有执行 `vfs_mountroot`。FAT12 读取程序只支持这个固定布局的测试盘。

要让系统从根卷启动，还需验证正式的挂载流程、[信任服务](ram-trust.md)和真实存储设备。本轮没有访问手机闪存或分区。
