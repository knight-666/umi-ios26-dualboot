# 小米 10 的虚拟定时器与中断

**这轮实验时实机只验证到第五版核心 7 诊断。** 这次在电脑上用同一套中断处理代码做了两种构建。只有第二种环境带可运行的 GICv3 模型。请勿将两种实验文件用于手机。

| 核对项 | UMI 地址配置 | QEMU virt 专用自检配置 |
| --- | --- | --- |
| 物理核心亲和编号 | 0x700 | 0 |
| GICD 和 GICR 基址 | 0x17a00000 和 0x17a60000 | 0x08000000 和 0x080a0000 |
| 共用的中断分发器 | 仅读取状态，需要固件已启用 Group 1 和亲和路由 | 虚拟机冷启动，由测试版初始化 |
| 验证范围 | 4 组到达 pe_init_fiq，访问硬件前停下 | 4 组到达 kernel_bootstrap，随后停在随机数服务的调用入口 |
| 核心 0 监控和返回安卓 | 未在手机上测试 | 单个模拟 CPU，无法验证 |

每种配置各测试逐对象链接和合并后链接，分别使用 2047 MiB 和 6335 MiB 可用内存。完整的外部扩展接口检查仍有 67 项未满足。实验构建仅用于查看启动过程。

## 从其他项目确认了什么

- [小米 10 的旧版驱动](https://github.com/JopangJovan/hackios-xnu-kernel-umi/blob/30cc789da2fab3bce00bdcc8b9d016ae9df4f9d7/xnu/files/osfmk/arm64/gic_v3_irq.c)和[小米 10S 的驱动](https://github.com/printlndarling/hakios-thyme/blob/a667e598565976b555c731b045f7ee063ac15221/kernel/xnu/files/osfmk/arm64/gic_v3_irq.c)都用 Group 1 IRQ，虚拟定时器的中断号为 27。用本地三份小米 10 参考设备树复核了地址、核心编号、19.2 MHz 和 PPI 编号 11。PPI 的中断号从 16 开始，11 对应 27。
- [HakiOS common](https://github.com/oosexgang/hakios-xnu-kernel/blob/af2c28996adea7dabcc63fe323a8170e1e8b9dd3/arch/arm64/kernel/gic_v3_irq.c#L336-L374)和[红米 K40](https://github.com/xiongnemo/hakios-alioth27/blob/7a72a4809f6b7bd17fe20ea57b1332deb6298a97/arch/arm64/kernel/gic_v3_irq.c#L336-L374)在上述版本中的驱动文件完全相同。两份代码属于同一实现。处理流程包括读取中断号、调用 XNU 的 rtclock_intr 和结束中断。
- [K40 平台补丁](https://github.com/xiongnemo/hakios-alioth27/blob/7a72a4809f6b7bd17fe20ea57b1332deb6298a97/kernel/patches/0002-platform-arm64.patch#L1340-L1357)指出物理定时器访问可能被固件拦截。[本地构建工具](../tools/build_umi_platform.py)仅改动固定版本的临时源码。两种构建的定时器和中断对象反汇编均有 CNTV 和 ICC Group 1 操作，没有写入 CNTP_CTL_EL0。

## 本次实现和边界

[启动入口和 IRQ 处理](../kernel/umi26_irq.c)检查核心编号、计时频率、系统寄存器接口和映射。通过 [GICR 搜索及配置](../kernel/umi26_irq.h)逐帧查找当前核心，只设置本核心的虚拟定时器。发现其他未支持的普通中断时，先结束已确认的中断再停止实验。没有外设中断驱动或多核调度支持。

[内存模拟测试](../tests/umi26_irq.c)检查乱序和缺失的核心、扩展帧、唤醒失败、计数器停滞、被占用的定时器、写入不生效以及保留其他中断等情况。轮询有时间和次数上限。单次硬件访问发生异常或不返回时仍有挂起风险。

[启动测试](../tools/probe_ram_mmu.py)在 virt 专用版本中安排三次间隔约 10 毫秒的单次定时器请求。中断由 QEMU 的 CPU 和 GIC 模型产生。每次都跟踪 XNU 的 sleh_irq、注册回调、rtclock_intr 和处理完成后的计数。四组共观察到 12 次完整处理。为了在正常调度开始前测试，专用版本暂时登记当前启动线程，并为中断提供单独的栈，完成后恢复。UMI 版本不包含这段早期自检。

启动器心跳计数 5 只表示 GIC 就绪。上述 12 次中断无法证明正常调度、每 10 秒一次的内核心跳和核心 0 监控已跑通。

## 未接入随机数服务的对照组

下文命令保留未接入服务的版本，便于复现原来的停止位置。后续[随机数服务测试](ram-rng.md)已越过这里。

本地模拟设备树现在包含空白的 8 KiB CHRP 选项区，供 IOKit 启动时读取。数据仅在实验环境中生成，不读取或写入手机的 NVRAM。

XNU 在 [vm_map_store_crypto_init](https://github.com/apple-oss-distributions/xnu/blob/xnu-12377.121.6/osfmk/vm/vm_map_store.c#L711-L725) 需要已经注册的随机数服务。四组 virt 自检在 crypto_random_kmem_ctx_size 入口检查到 g_crypto_funcs 为空，于调用前停止。启动器提供的 256 字节初始随机数据不能代替这个服务。需要接入匹配的正式实现并验证初始化顺序。没有跳过这一步或伪造返回值。

## 复查方法

使用[页表实验](ram-heartbeat.md)相同的工具和本地 EFI，沿用[内核本体实验](ram-platform.md)的环境变量。默认构建保留 UMI 地址。若要验证 QEMU 的中断模型，请另建目录，并同时给编译和测试命令传入 `--virt-irq`。链接命令在完整扩展接口检查仍失败时按原约定返回 3，必须确认两份独立内核均链接成功。

```sh
cd "$LAB"
D=$(mktemp -d "$LAB/irq-virt.XXXXXXXX")
python3 "$REPO/tools/build_umi_platform.py" "$LAB/release" "$ALIOTH" "$D/obj" --virt-irq
python3 "$REPO/tools/link_umi_core.py" mm-final/input.list "$TOUCH" "$RUNTIME" "$D/report" \
    --touch --ram-platform "$D/obj" --ld "$LD64" --nm "$NM" --baseline "$BASELINE"
python3 "$REPO/tools/probe_ram_mmu.py" "$D/report/standalone" --nm "$NM" \
    --loader "$REPO/out/umi26-xnu-probe/loader.efi" --virt-irq
cd "$REPO"
python3 -m unittest discover -s tests
```

本轮通过 66 项自动测试。另用两种主板接口，分别在独立头文件和内核头文件环境下编译，四套 ARM64 组件各通过相同的 57 项检查。

仓库只收录适配代码、测试和说明。构建输入、临时源码、内核、启动包与跟踪日志保留在本地。
