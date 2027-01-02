# 小米 10 从 BSD 初始化到系统根目录

**八核 QEMU 里的实验 XNU 已把只读测试卷挂入系统挂载表，能按 `/` 和文件系统编号找到同一个卷。** 以它为起点，XNU 的 `namei` 能找到指定文件。单文件盘核对了 5,000 字节，双文件盘交替读取并核对了 9,096 字节。这一步使用单独初始化的 BSD 组件。正常的 `bsd_init`、根卷认证和全局根目录交接尚未执行。未在手机上运行这项测试。

## 这次实际走了哪条路径

[旧测试](umi-apfs-probe.md)自己提供挂载点、静态文件节点和路径分解函数。[根挂载测试](../kernel/umi26_root.h)沿用其两张合成盘和数据核对逻辑，增加以下步骤。每次启动都用新虚拟机，核心 0 监控，核心 7 运行 XNU。

1. 在 [M18](../kernel/umi26_m18.h) 开启中断后检查挂载表和根设备初始状态。按需运行 `throttle_init`、`kauth_init`、`proc_ro_alloc`、`fdt_init`、`bsd_bufferinit` 和 [`vfsinit`](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/bsd/vfs/vfs_init.c#L311-L385)。此时由 XNU 初始化文件节点表、名称缓存、操作表和内部设备树。内核进程的只读数据区使用现有启动凭据，路径查找时仍经过 MAC 预检查入口。此处仅验证内核自身查找路径，未验证用户进程权限。
2. 只在没有其他根文件系统候选时用 `vfs_fsadd` 声明 `VFS_TBLCANMOUNTROOT`。实验指定合成块设备的设备号，让 XNU 的 `vfs_mountroot` 创建并打开块设备节点，再通过 `VFS_MOUNT` 提交挂载。没有运行 IOKit 自动选盘，也没有挂载手机分区。
3. [XNU 打开块设备](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/bsd/miscfs/specfs/spec_vnops.c#L479-L495)时会临时改用 512 字节计算容量。[测试驱动](../kernel/umi26_block.c)只允许按序从 4,096 切换到 512，再恢复到 4,096 字节。此操作不写盘，恢复前不接受数据请求。
4. 成功时检查 `VFS_START`、挂载标志、设备号、按名称和文件系统编号查询的结果。此时注销文件系统应得到 `EBUSY`。通过 `VFS_ROOT` 取得起点，使用 [`NAMEI_ROOTDIR`](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/bsd/vfs/vfs_lookup.c) 只为本次查找指定根，禁止跟随符号链接。由 `vnode_create` 分配根、目录和文件节点。每次使用结束归还临时引用，节点和已打开的根设备保留到虚拟机结束。
5. 首先用错误目录，再用不存在的文件名，均须得到 `ENOENT`。第三次查找读出目标，跨块读取并检查文件结尾。双文件盘还要在第一次和第二次读取之间查找并读出兄弟文件。另一工作线程逐字节核对结果和缓冲区边界。磁盘元数据损坏时要求首次根挂载返回 `ENODEV`，挂载表保持空，文件系统能正常注销，不读文件。

## 交替读取为什么重要

两个文件如果共用一个节点，查找第二个文件可能改变第一个文件后续读到的内容。现在每个文件各有一个节点和自己的长度。每次读取都从节点确认当前文件，换文件时使共享缓存失效。在[双文件用例](../kernel/umi26_vfs.h)中，按以下顺序读取。

1. 从 `/SYS/INIT` 读出前 4,090 字节，保留节点的临时引用。
2. 另查 `/SYS/ALPHA.TXT`，确认节点不同。读完 4,096 个 X，归还该节点引用。
3. 直接用第一步的节点，从偏移 4,090 继续读取 910 字节，检查文件末尾。期间没有再次按路径查找 INIT。

两份输出缓冲区均有边界检查。双文件盘的五次数据块读取应依次落在 92、93、91、92、93。该实验只验证同一工作线程里的交替读取，多线程并发访问尚未测试。

## 如何复测

按[两张盘的生成说明](umi-apfs-probe.md)准备 `UMI26_TEST_APFS` 和 `UMI26_TEST_APFS_ALT`，使用[配对构建与链接环境](ram-paired.md)。分别在新目录构建，给平台构建命令添加 `--paired --m18 --volume-probe --apfs-fixture "$UMI26_TEST_APFS" --root-probe`，第二次换用另一张盘。每次将 `ROOT_PAIR` 指向本次链接的 `report/standalone` 后执行以下命令。

```sh
for name in direct combined; do
    python3 tools/probe_efi_m12.py --umi "$UMI" --firmware "$QEMU_EFI" \
        --kernel "$ROOT_PAIR/$name.macho" --m18 --volume-probe --apfs \
        --root-probe --trace-workers
done
```

本轮在 6 GiB 虚拟机上使用 direct、combined 两种无内核扩展的构建。每种构建分别对两张盘运行正常、检查点损坏、文件树损坏三种情况，**12 次均通过**。完整内核扩展接口链接仍缺 67 个导出符号，测试没有加载外部内核扩展。四份根挂载测试内核均被手机和普通 M18 的打包配置拒绝。

[QEMU 8.2 跟踪器](../tests/umi26_tcg_m17.c)记录实际执行的函数入口和当时的工作线程轮次。[电脑端](../tools/probe_efi_m12.py)要求回执、每个函数次数和调用顺序全部吻合。普通私有挂载的回执无法代替根挂载回执。每轮虚拟机只做一次根挂载尝试，后续继续调度，合计执行 1,200 次工作任务。

| 合成盘情形 | 完成块数 | 启动挂载卷 | 路径查找 | 文件字节 |
| --- | ---: | ---: | ---: | ---: |
| 正常，单文件 | 21 | 1 | 3 | 5,000 |
| 正常，双文件 | 24 | 1 | 4 | 9,096 |
| 检查点映射损坏 | 2 | 0 | 0 | 0 |
| 文件系统树损坏 | 19 | 0 | 0 | 0 |

单文件正常时还应观察到三次创建节点、三次路径预检查、五次分量查找、三次读文件、两次数据搬运。双文件正常时这五组数字依次为 4、4、7、4、3。跟踪器要求 `_panic`、`_bsd_init`、`_trust_cache_runtime_init`、`_IOSecureBSDRoot` 和 `_set_rootvnode` 均未进入。这能区分隔离实验与后续正式启动。测试不会让启动线程从这些局部初始化状态继续运行。

[三级 APFS 根卷测试](umi-apfs-tree.md)已扩展到多层目录。该配置在每个文件读取完毕后归还文件节点，仅保留目录节点。[正常启动的独立观察](umi-bsd-boot.md)则在调用 `bsd_init` 之前停在 Image4 检查。以下是完整启动仍需分别验证的环节。

## 需要分别拿到的证据

| 阶段 | XNU 实际做什么 | 怎样判定通过 |
| --- | --- | --- |
| 进入 BSD 前 | [启动线程](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/osfmk/kern/startup.c#L817-L923)完成信任缓存初始化、静态信任缓存加载和系统锁定，再调用 `bsd_init` | 跟踪正常路径实际到达 `bsd_init`。此前[独立内核诊断](ram-trust.md)报告 Image4 和 AMFI 未注册，[信任缓存初始化](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/bsd/kern/kern_trustcache.c#L582-L604)会检查二者和接口版本 |
| 建立文件环境 | [BSD](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/bsd/kern/bsd_init.c#L518-L702)初始化内核进程、凭据、文件描述符、缓冲区和虚拟文件系统 | `bsd_bufferinit`、`vfsinit` 正常返回，文件节点表、名称缓存、操作表和文件系统类型均已初始化。单独执行 `vfs_op_init` 只覆盖其中一项 |
| 确认根设备 | [`bsd_autoconf` 和 `setconf`](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/bsd/kern/bsd_init.c#L1113-L1158)通过 IOKit 查找根设备 | 核对 `IOFindBSDRoot` 返回值、设备名和设备号与本次测试盘一致。发现错误后填入的备用设备名不能算成功。[内存盘注册](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/iokit/bsddev/IOKitBSDInit.cpp#L771-L837)使用 4 KiB 单位 |
| 挂入系统 | [`vfs_mountroot`](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/bsd/vfs/vfs_subr.c#L1233-L1287)用 `bdevvp` 取得块设备节点，筛选能挂根的文件系统并调用挂载函数 | 核对实际选中的文件系统、返回值和挂载表成员。成功后由 XNU 调用 `mount_list_add`。挂载失败时 [BSD 会重试](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/bsd/kern/bsd_init.c#L885-L914)，应分别记录第一次错误和重试次数 |
| 建立 `/` | [根目录交接](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/bsd/kern/bsd_init.c#L916-L954)标记 `MNT_ROOTFS`，调用 `VFS_ROOT`，再用 [`set_rootvnode`](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/bsd/kern/bsd_init.c#L424-L446)交接根节点 | `rootvp` 是设备节点，`rootvnode` 是目录节点。检查根目录属于目标挂载点，且与内核进程当前目录一致。保留系统要求的卷认证，单独记录结果 |
| 从根目录读取 | [`vnode_lookup`](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/bsd/vfs/vfs_subr.c#L7747-L7805)经 `vnode_lookupat` 进入 `namei` 解析路径 | 系统查找已知文件并逐字节核对，错误路径返回 `ENOENT`。再检查节点引用已释放。后续 [挂载 `/dev` 和启动用户任务](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/bsd/kern/bsd_init.c#L999-L1050)分别验收 |

## 参考项目提供了哪些证据

- **小米 10 标准版**的[运行记录](https://github.com/EndermanV/hackios-xnu-kernel-umi/blob/eeb043a4fc41fd995aa87db2543250cc0dbde613/devices/xiaomi-mi-10/uefi/README.md#L28-L39)区分了内存盘挂载 APFS、静态初始进程运行和 iOS 16.5 桌面。它的[注册补丁](https://github.com/EndermanV/hackios-xnu-kernel-umi/blob/eeb043a4fc41fd995aa87db2543250cc0dbde613/xnu/hakios.patch#L1254-L1311)同时接入根挂载回调和文件节点操作表。XNU 也提供[声明根挂载能力的接口](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/bsd/vfs/kpi_vfs.c#L1067-L1073)，只注册普通挂载回调不足以进入本地根设备的候选列表。
- **小米 10S**的[卷初始化](https://github.com/printlndarling/hakios-thyme/blob/c7364b09cd5414f0da9297d5c46e6a0ccfd910c7/kernel/xnu/files/bsd/miscfs/apfs/apfs_vfsops.c#L992-L1007)从设备节点查询块大小。[创建文件节点](https://github.com/printlndarling/hakios-thyme/blob/c7364b09cd5414f0da9297d5c46e6a0ccfd910c7/kernel/xnu/files/bsd/miscfs/apfs/apfs_vfsops.c#L599-L615)时把挂载点、操作表和根目录标记交给 `vnode_create`。这两处都依赖系统已具备相应的设备和文件环境。
- **小米 10 至尊版**的 [rd12 日志](https://github.com/ClEirayiya/MI10U-ios26/blob/d7ed7c3eb49ef293559cb31c5b78ede7ccd3a3a0f90537cc04be37140a5fc582/logs/cas-rd12-kernel.txt#L3-L14)把常驻内存的根盘与随载荷带入的辅助盘分开。该轮[桌面进程仍有崩溃](https://github.com/ClEirayiya/MI10U-ios26/blob/d7ed7c3eb49ef293559cb31c5b78ede7ccd3a3a0f90537cc04be37140a5fc582/docs/cas-ios26-status.md#L32-L45)。设备清单、根挂载和桌面运行需要各自的证据。

下一步可在电脑上把[两张合成盘](umi-apfs-probe.md)分别作为候选盘和干扰盘，交换顺序，确认按指定设备选择根卷。损坏目标盘时应记录挂载失败，不能把另一张可读盘当成目标盘。正式启动的判据还需满足上表，单独的选择测试不能证明手机已从根卷启动。
