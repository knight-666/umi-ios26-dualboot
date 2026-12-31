# XNU 块设备注册与读回

**八核 QEMU 已通过。** 实验 XNU 能给一块 64 KiB 的内存盘分配设备号，按设备号分发请求，读完后注销设备。驱动只接收测试程序预留的缓冲区。整个实验不接触手机、真实 UFS 或系统分区。

[上一轮](umi-storage-roadmap.md)让工作线程直接调用内存读取函数。本轮把读取函数放进[测试驱动](../kernel/umi26_block.c)。提交线程根据设备号查 XNU 的块设备表，再调用表中的策略函数。XNU 发出完成通知后，另一个线程检查数据和错误码。

## 结果

| 独立链接版本 | 场景 | 调度耗时 | 请求数 | 正确读取 | 正确拒绝 | 完成通知 | 设备槽已释放 |
| --- | --- | ---: | ---: | ---: | ---: | ---: | --- |
| direct | 全部请求 | 31.297 秒 | 144 | 136 | 8 | 144 | 是 |
| direct | 首次读取后关闭 | 31.092 秒 | 1 | 1 | 0 | 1 | 是 |
| combined | 全部请求 | 31.412 秒 | 144 | 136 | 8 | 144 | 是 |
| combined | 首次读取后关闭 | 31.010 秒 | 1 | 1 | 0 | 1 | 是 |

每次测试都跑完 [M18 短测](umi-m18.md)的 600 轮调度、1,200 次工作回调。耗时覆盖整段调度。全量场景在第 144 轮后注销设备，提前关闭场景在第 1 轮后注销。后面的调度轮次没有向已注销的设备发送请求。

- 全量场景覆盖 16 个 4 KiB 块的全部 136 个连续区间，累计核对 3,342,336 字节。每轮同时检查源盘、读取区、未使用区域和两侧保护区。
- 8 个错误请求分别为写入、错误的次设备号、起点越界、末端越界、长度未对齐、缓冲区过小、零长度和负块号。逐项验证错误码、未传输字节数和输出区未变。写入返回 `EROFS`。
- 两次注册调用中，第一次成功，第二次被拒绝。分别检查只写、读写、错误次设备号和重复打开，查询块尺寸、块数和只读状态。关闭后调用一次注销接口，再查询原槽确实空闲。
- [QEMU 指令跟踪](../tests/umi26_tcg_m17.c)在核心 7 独立计数。每次请求依次进入提交函数、驱动策略、`buf_biodone`、完成回调和另一个工作线程的校验函数。四次测试均未漏记，未进入 `panic`、`trust_cache_runtime_init` 或 `bsd_init`。

## 这次走过的内核路径

1. [ARM64 设备表](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/bsd/dev/arm64/conf.c)为自定义驱动保留了 8 至 15 号槽。测试通过 [bdevsw_isfree、bdevsw_add 和 bdevsw_remove](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/bsd/kern/bsd_stubs.c)管理一个空槽，按主设备号找驱动，驱动再核对次设备号。
2. 目前停在 [BSD 初始化](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/bsd/kern/bsd_init.c)之前，常规缓冲池尚未初始化。驱动用一个独立的静态 `struct buf`，一次只处理一个请求。用 [XNU 缓冲区接口](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/bsd/vfs/vfs_bio.c)设置块号、长度、数据区和一次性回调。请求带 `B_RAW`，完成通知交还这块静态缓冲区，不进入普通缓冲池的分配或回收流程。
3. 每轮第一个工作线程通过 `bdevsw[major(dev)].d_strategy` 提交请求。驱动只读自制数据，检查地址、长度、操作与范围。它通过 XNU 的 `buf_biodone` 返回结果。第二个工作线程确认回调已结束，状态和内容符合预期后，启动线程才可处理下一轮或注销设备。
4. [EFI 观察程序](../tests/umi26_efi_m12.c)两次确认核心 7 已下线，随后在释放内存前复制汇总。串口的 `BLOCK` 记录有八个整数，依次为标记、状态、检查位、策略请求数、读取成功数、拒绝数、读取字节数、完成通知数。[电脑检查程序](../tools/probe_efi_m12.py)分别核对调度、设备和指令跟踪结果。状态 0 对应全量测试，7 只在预设的提前关闭场景有效。两者都要求检查位为 255。

## 如何复测

沿用[本地独立链接环境](ram-paired.md)和 M18 的本地依赖。在新目录构建，平台构建命令使用以下选项。

```sh
cd "$LAB"
D=$(mktemp -d "$LAB/block.XXXXXXXX")
python3 "$REPO/tools/build_umi_platform.py" "$LAB/release" "$ALIOTH" "$D/obj" --paired --m18 --block-probe
```

随后按原流程调用 `link_umi_core.py`。完整扩展接口仍缺 67 项。确认两种无外部扩展的独立链接成功后，在 QEMU 8.2 上运行以下测试。

```sh
cd "$REPO"
for name in direct combined; do
    python3 tools/probe_efi_m12.py --umi "$UMI" --firmware "$QEMU_EFI" \
        --kernel "$D/report/standalone/$name.macho" --m18 --block-probe --trace-workers
done
python3 -m unittest discover -s tests
```

`--block-probe` 只允许在虚拟机短测中使用，和 `--disk-probe` 互斥。检查工具拒绝将两种存储实验混用，也拒绝把它们当作普通版或手机版 M18。重新编译的原版 M18 在手机和虚拟机两套配置下的四份内核文件都与原文件逐字节相同。

## 下一步

后续的[设备节点与 FAT12 实验](umi-volume-probe.md)已验证 devfs 内部节点的创建、查找和删除。还没有挂载 `/dev` 或经过 [spec_strategy](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/bsd/miscfs/specfs/spec_vnops.c) 的完整虚拟文件系统路径。后续需验证正常初始化后能否从设备节点读回同一份数据，再单独测试文件系统挂载。当前没有挂载 APFS 或加载 iOS 用户空间，也没有改变 [Image4 和 AMFI](ram-trust.md) 的状态。
