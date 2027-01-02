# 小米 10 存储调查与只读验证计划

**八核虚拟机中的 XNU 已通过只读测试盘验证。** 需要分开回答三个问题。内核能否读到正确的块？文件系统能否从这些块里找到文件？系统能否把这个卷挂到根目录 `/`？块读取和受限的路径查找已在电脑上验证。正常系统根目录挂载仍未完成。小米 10 的 M18 测试包只测线程调度，手机尚未读取测试盘。

## 参考项目的路径

| 机型 | 公开证据 | 能借鉴什么 |
| --- | --- | --- |
| 小米 10 标准版 umi | 作者[记录了内存盘挂载 APFS、运行 PID 1](https://github.com/EndermanV/hackios-xnu-kernel-umi/blob/eeb043a4fc41fd995aa87db2543250cc0dbde613/devices/xiaomi-mi-10/uefi/README.md#L28-L39)，也记录了 [iOS 16.5 从内存启动到桌面](https://github.com/EndermanV/hackios-xnu-kernel-umi/blob/eeb043a4fc41fd995aa87db2543250cc0dbde613/devices/xiaomi-mi-10/uefi/README.md#L270-L275) | 持久化是另外一条路径。[菜单补丁](https://github.com/EndermanV/hackios-xnu-kernel-umi/blob/eeb043a4fc41fd995aa87db2543250cc0dbde613/devices/xiaomi-mi-10/experimental/native-usb/patches/ufs-disk-menu-root-blocks.patch#L21-L48)检查 UFS 上 APFS 容器的标记、块大小和块数，发布只读的 `darwin_root`。这个补丁只负责交接，不能代替内核文件系统 |
| 小米 10S thyme | [桌面运行记录](https://github.com/printlndarling/hakios-thyme/blob/c7364b09cd5414f0da9297d5c46e6a0ccfd910c7/devices/thyme/docs/official-ui-soak-60hz.md#L8-L21)使用 RAM 配置。作者另[报告持久化版](https://github.com/printlndarling/hakios-thyme/blob/c7364b09cd5414f0da9297d5c46e6a0ccfd910c7/README.md#L46-L48)在独立区域放 APFS 根卷，另用 HFSX 存放 `/private/var` | 源码区分[通过启动器代读和原生 UFS 读](https://github.com/printlndarling/hakios-thyme/blob/c7364b09cd5414f0da9297d5c46e6a0ccfd910c7/kernel/drivers/storage/hakios.ufs.c#L482-L602)，另有 [APFS 挂载入口](https://github.com/printlndarling/hakios-thyme/blob/c7364b09cd5414f0da9297d5c46e6a0ccfd910c7/kernel/xnu/files/bsd/miscfs/apfs/apfs_vfsops.c#L1199-L1238)。仅凭 RAM 运行记录无法判定持久化版使用哪种读法 |
| 小米 10 至尊版 cas | [rd12 原始日志](https://github.com/ClEirayiya/MI10U-ios26/blob/d7ed7c3eb49ef293559cb31c5b78ede7ccd3a3a0f90537cc04be37140a5fc582/logs/cas-rd12-kernel.txt#L3-L14)明确记录常驻内存的镜像为根盘 `md0`，随载荷带入的小盘为 `md1`。[设备清单](https://github.com/ClEirayiya/MI10U-ios26/blob/d7ed7c3eb49ef293559cb31c5b78ede7ccd3a3a0f90537cc04be37140a5fc582/logs/cas-rd12-kernel.txt#L1002-L1005)也有两个盘 | 26.6.2 用户态实验可先分离根盘和辅助盘。该轮[桌面进程仍然崩溃](https://github.com/ClEirayiya/MI10U-ios26/blob/d7ed7c3eb49ef293559cb31c5b78ede7ccd3a3a0f90537cc04be37140a5fc582/docs/cas-ios26-status.md#L32-L45)，这份日志没有验证从 UFS 启动 26.6.2 |

以上均为作者的公开记录。三台机器的启动器、盘名、内存预留和分区布局有差异，见[逐项对照](porting.md)。不能从机型接近推断驱动可直接复用。

## 本地内核具备哪些入口

在仓库根目录运行。第一行只需要 Python 标准库和本地构建的无外部扩展版文件，第二行用合成数据测试工具。

```sh
python tools/audit_umi_storage.py /path/to/report/standalone/direct.macho
python -m unittest discover -s tests -p test_umi_storage.py
```

[工具](../tools/audit_umi_storage.py)只读普通文件，不调用设备工具，不执行镜像。它解析 ARM64 Mach-O 的 `LC_SYMTAB`，只匹配 `__TEXT_EXEC,__text` 中精确同名的代码符号，复用[静态入口检查](../tools/ram_executable.py)。遇到未定义引用、动态库加载命令、缺失符号表或不匹配的入口就报错。报告只列预选的名称，不输出文件路径、地址或完整符号表。

[M18](umi-m18.md) 小米 10 独立链接版有 165,463 条符号表记录，[M17 真机测试](umi-m17.md)对应的版本有 165,458 条。两个文件的未定义引用和动态库加载命令均为 0。以下结果已与 `llvm-nm` 交叉核对。

| 预选代码符号 | 找到 / 检查 | 说明 |
| --- | ---: | --- |
| BSD 根设备与设备注册 | 7 / 7 | 包括 `IOFindBSDRoot`、`vfs_mountroot` 和创建设备节点的入口 |
| 内存设备 | 5 / 5 | 有注册、查找、范围查询、块请求和字符读写入口 |
| 镜像、VFS 和 APFS 卷标识 | 5 / 5 | 查询卷标识与读取整个文件系统是两种能力 |
| 10S 文件系统与 UFS 驱动 | 0 / 8 | 未见同名的 APFS、RAMFS 挂载或 UFS 初始化、读取入口 |

`found` 只代表相应名称落在代码区，无法证明函数已调用或完整实现。`not_seen` 也可能由改名、内联或符号裁剪造成。零未定义引用只描述这份静态文件。运行时仍需要设备注册、可用的文件系统和正常的[信任服务](ram-trust.md)。M17 和 M18 在这些步骤前结束。

## 自制测试盘与下一步

1. **合成盘已完成。** [离线测试](../tests/test_umi_disk.py)在电脑上生成 64 KiB 已知内容，分成 16 个 4 KiB 块，每块有独立编号和可校验的内容。仅向测试代码交付这段缓冲区及其长度。拒绝外部地址、真实设备和写请求，不注册系统根盘。
2. **边界测试已通过。** Linux 主机与 Unicorn ARM64 模拟器分别运行[同一段读取代码](../kernel/umi26_ramdisk.h)。每次遍历全部 136 个合法连续范围，包括首块、末块和跨 16 KiB 页的读取。逐字节检查结果，另外拒绝 17 种无效输入，包括写请求、截断、越界、地址回绕、空指针与缓冲区重叠。每次都复核源盘和输出保护区。复测命令为 `python3 -m unittest discover -s tests -p test_umi_disk.py -v`，需要 Clang、LLD 和 Unicorn。该代码没有打入 M18 真机包。
3. **已接入虚拟机内的 XNU。** 在 [M18](umi-m18.md) 的 600 轮短测中，前 153 轮让[两个工作线程](../kernel/umi26_disk_probe.h)交替读盘和校验。每轮先执行的线程发起请求，另一个线程复核原盘、读取区和两侧保护区。其余 447 轮继续测试线程切换。核心 0 观察到核心 7 两次下线状态后，在释放内存之前复制统计结果。

### 八核 QEMU 实测

| 链接与场景 | 调度历时 | 正确读取 | 正确拒绝 | 校验通过的字节数 | 首次故障 |
| --- | ---: | ---: | ---: | ---: | --- |
| direct 正常 | 31.361 秒 | 136 | 17 | 3,342,336 | 无 |
| direct 翻转读取区首字节 | 31.163 秒 | 135 | 17 | 3,338,240 | 第 1 轮，内容错误 |
| direct 模拟误接受写请求 | 31.229 秒 | 136 | 16 | 3,342,336 | 第 139 轮，拒绝失败 |
| combined 正常 | 31.200 秒 | 136 | 17 | 3,342,336 | 无 |

盘只有 64 KiB。因为遍历了从任意起始块到任意结束块的连续范围，同一块会被反复读取。全部成功时累计读取 816 个 4 KiB 块。模拟误接受写请求仅改变返回值，没有向盘中写入数据。

四次指令跟踪均观察到 153 次请求、153 次检查和 1,200 次工作回调。每对读盘与检查之间都有线程切换。调度结果和盘的结果分别验证。两种故障都能跑完 600 轮，仍会在盘的专用记录中报告错误。四次均未进入 BSD 初始化、信任缓存初始化或内核崩溃处理函数。

### 复测

按[独立链接流程](ram-paired.md)在独立目录使用 `--paired --m18 --disk-probe` 构建，令 `DISK_PAIR` 指向对应的 `report/standalone`。跟踪需要 QEMU 8.2。以下命令仅在电脑上运行。

```sh
python3 tools/probe_efi_m12.py --umi "$UMI" --firmware "$QEMU_EFI" --kernel "$DISK_PAIR/direct.macho" --m18 --disk-probe --trace-workers
python3 tools/probe_efi_m12.py --umi "$UMI" --firmware "$QEMU_EFI" --kernel "$DISK_PAIR/combined.macho" --m18 --disk-probe --trace-workers --quick
python3 -m unittest discover -s tests
```

[镜像检查](../tools/m12_image.py)拒绝把测试盘版本装入手机或普通 M18 虚拟机配置，反向混用也会被拒绝。重新构建未开测试盘选项的手机、虚拟机两套 M18 内核，direct 和 combined 四份文件均与修改前逐字节一致。

### 下一步

[BSD 块设备注册和按设备号读回](umi-block-probe.md)已在虚拟机中单独验证。[FAT12](umi-volume-probe.md) 与 [APFS](umi-apfs-probe.md) 的私有只读挂载、路径分解和读取已在虚拟机内通过。[隔离的 BSD 组件测试](umi-bsd-root.md)已让 XNU 挂载根设备、分配文件节点，再用 `namei` 从指定根目录查找并读取文件。[三级 APFS 读取](umi-apfs-tree.md)已在内核里验证。下一步需补齐[启动所需信任服务](umi-trust-readiness.md)，再验证[正常 BSD 启动](umi-bsd-boot.md)时的根设备选择、根卷认证和全局根目录交接。真实 UFS 和分区操作不在这轮范围内。

两个容易出错的地方来自 Apple 公开 XNU 源码。

- [根设备查找](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/iokit/bsddev/IOKitBSDInit.cpp#L771-L837)把内存盘的基址和长度右移 12 位交给 `mdevadd`，单位为 4 KiB。这里不能直接填 16 KiB 页数。还需单独检查基址、长度、转换范围和缓冲区生命周期。
- [内存设备](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/bsd/dev/memdev.c#L195-L253)有只读标志，但[注册时](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/bsd/dev/memdev.c#L695-L705)没有自动设置它。[块请求处理](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/bsd/dev/memdev.c#L304-L355)也包含写分支。只读保障需覆盖打开、字符读写和块请求三处，单靠挂载选项不够。
