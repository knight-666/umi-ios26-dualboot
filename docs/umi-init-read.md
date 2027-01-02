# 首个用户程序能读到哪一步

**XNU 已在虚拟机里找到并读完自编 ARM64 程序，尚未执行它。** [正常启动](umi-bsd-boot.md)的四次复测都在信任缓存初始化时因缺少 Image4 停止，AMFI 也未注册。以下实验单独初始化部分 BSD 组件，不会让正常启动跳过此处。

## 为什么另做一张测试盘

目标 XNU 的 [load_init_program](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/bsd/kern/kern_exec.c#L8030-L8125) 默认找 `/sbin/launchd`。[小米 10 参考项目](https://github.com/EndermanV/hackios-xnu-kernel-umi/blob/eeb043a4fc41fd995aa87db2543250cc0dbde613/devices/xiaomi-mi-10/uefi/README.md#L28-L39)记录了静态初始进程。对本地参考构建做只读检查，结果如下。

| 本地盘 | 文件 | 压缩类型 | 解压后看到的装载信息 |
| --- | --- | --- | --- |
| root.apfs | /sbin/init | 4 | ARM64，LC_UNIXTHREAD |
| system.apfs | /sbin/launchd | 3 | ARM64，LC_UNIXTHREAD |

该根盘查不到 `/sbin/launchd` 和 `/usr/lib/dyld`。上述两个程序都没看到 LC_LOAD_DYLINKER、LC_MAIN 和 LC_CODE_SIGNATURE。文件名无法证明来源或签名状态。未把参考盘里的程序放进本实验。

[测试程序](../tests/umi_init.c)编译时以 iOS 16.5 为最低目标，入口由 LC_MAIN 描述，需要 dyld 和 libSystem。它没有系统服务管理功能。合成 APFS 盘只有 `/sbin/umi-init`，缺少所需的加载器和库。未把它改名为 launchd，也没有把这张盘当作可启动的 iOS 系统卷。

## 虚拟机具体做了什么

1. 按[根挂载实验](umi-bsd-root.md)建立临时根目录。先查默认路径并要求得到 ENOENT，再显式查找测试文件。这是两次独立的查找，不改变 XNU 的启动路径。
2. [内核读入测试](../kernel/umi26_init_read.h)使用 [XNU 读取可执行文件头时的接口](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/bsd/kern/kern_exec.c#L3028-L3043)。四次 `vn_rdwr` 均经过 [mac_vnode_check_read](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/bsd/vfs/vfs_vnops.c#L1023-L1099)，第一次读完后调用 `grade_binary` 检查架构。进入 MAC 检查函数不能证明 AMFI 已加载。
3. 虚拟内存页为 16 KiB，文件里的 CodeDirectory 每 4 KiB 记录一次摘要。先检查全部 13 个摘要，再翻转内存副本偏移 16,384 的一位，要求在第 5 个摘要处失败。恢复后再核对全部 13 个，共计算 31 次 SHA-256。另一个工作线程核对全文件与缓冲区边界。此处只检查固定样本的字节完整性，没有验证签名者身份。
4. direct 和 combined 两份内核各跑三次。六次均符合预期。两份镜像都无法通过手机打包检查。

| 每份内核的测试 | 块请求与完成数 | 读入程序字节 | 结果 |
| --- | ---: | ---: | --- |
| 正常盘 | 32 | 50,096 | 架构和内容匹配 |
| 损坏检查点 | 2 | 0 | 拒绝挂载 |
| 损坏文件树 | 19 | 0 | 拒绝挂载 |

## 如何复测

在 Linux 上用本地已有的 Clang、ld64.lld 20.1.2、iPhoneOS 16.5 SDK 和[生成合成盘使用的 mkapfs.py](umi-apfs-probe.md)。本次生成环境为 UID 0。构建器校验生成器、程序和磁盘的完整摘要，拒绝其他布局和已存在的输出文件。

```sh
work=$(mktemp -d)
export UMI26_TEST_APFS_INIT="$work/init.apfs"
python3 tools/build_init_fixture.py "$SDK" "$MKAPFS" "$UMI26_TEST_APFS_INIT"
```

按[根挂载复测步骤](umi-bsd-root.md#如何复测)准备全新构建目录。平台参数为 `--paired --m18 --volume-probe --root-probe --apfs-fixture "$UMI26_TEST_APFS_INIT"`。把 ROOT_PAIR 指向新生成的 report/standalone。跟踪器按内核符号识别此样本。

```sh
for name in direct combined; do
    python3 tools/probe_efi_m12.py --umi "$UMI" --firmware "$QEMU_EFI" \
        --kernel "$ROOT_PAIR/$name.macho" --m18 --volume-probe --apfs \
        --root-probe --trace-workers
done
```

后续需要在[两项信任服务](umi-trust-readiness.md)真实注册并正常验签后，由 [BSD 初始化](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/bsd/kern/bsd_init.c#L1048-L1110)交接系统根目录，观察启动程序的加载、首次返回用户态和 PID 1 发出的可核实信号。读取程序、创建内核任务或仅命中装载函数都不能证明这个进程已经运行。
