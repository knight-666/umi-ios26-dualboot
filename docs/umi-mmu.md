# M10 核心 7 开启 MMU 后执行独立程序

**小米 10 标准版一次临时启动返回 `M10-00-5`。** 核心 7 开启地址转换后，用 16 KiB 页表从虚拟地址执行固定的 ARM64 程序，核心 0 核对了五次心跳、退出、下线和内存回收。此次没有刷写分区，也没有加载 XNU 或系统卷。

从电脑发出重启请求起算，约 14.1 秒时 Fastboot 确认临时启动，28.6 秒时收到 M10 回执，133.0 秒时同一台手机重新连上 ADB，145.1 秒时确认安卓已完成启动。电脑核对了设备身份、变化的启动标识和开机完成属性。时间包含 USB 枚举和轮询延迟。

## 如何证明页表生效

[M9](umi-heartbeat.md) 直接在物理地址运行。M10 给同一份程序安排两个地址，先在原地址开启 MMU，再跳到第二个地址。程序每次发心跳都根据当前执行位置计算所在页的地址，并让处理器查询这个地址指向哪一页。核心 0 同时检查这两个值。即使能读写通信区，留在原地址执行也无法通过。

| 核心 7 使用的虚拟地址 | 对应的物理地址 | 权限和用途 |
| --- | --- | --- |
| `0x103000000` | `0x103000000` | 只读、可执行，用于开启和关闭 MMU 以及异常入口 |
| `0x103004000` | `0x103000000` | 只读、可执行，五次心跳必须从此处发出 |
| `0x140000000` | `0x140000000` | 可读写、不可执行，用于核心间通信 |

[页表生成和回读检查](../loader/umi26_m10_tables.h)使用 36 位低地址空间。核心 0 先核对 2 GiB 候选区，再向固件申请 16 KiB 代码和 64 KiB 数据，共 80 KiB。数据区的第一页用来通信，后面三页存放一个二级表和两个三级表。核心 0 检查全部 6144 个表项，只有两个表指针和三个末级映射有效。核心 7 的临时地址空间没有映射页表本身或外设。

[核心 7 的切换代码](../loader/umi26_m10_code.h)保留原来的控制寄存器，使用单独的异常入口。每次心跳记录 SCTLR_EL1、TCR_EL1、TTBR0_EL1 和 AT S1E1R 查询得到的 PAR_EL1。[核心 0](../loader/umi26_heartbeat.h)核对 MMU 开关、16 KiB 配置、页表根、地址及 M9 的核心编号、时间戳和本轮标记。每次都要等核心 0 回应才能继续。

收到第五次回应后，核心 7 跳回原地址，恢复控制寄存器，回报关闭 MMU 后的执行位置和状态，再请求下线。核心 0 必须两次查到已下线才会清理并归还内存。若启动后缺少正常退出证明，保留占用到重启，避免提前复用。电脑只能读取汇总结果，不能从 USB 上传程序、指定地址或读取原始内存。

## 参考依据

- [小米 10 启动器](https://github.com/EndermanV/hackios-xnu-kernel-umi/blob/eeb043a4fc41fd995aa87db2543250cc0dbde613/devices/xiaomi-mi-10/loader/loader.c#L690-L808)提供了恢复页表寄存器、清除旧转换和同步指令的顺序参考。
- [UniXNU-umi 的多核核对脚本](https://github.com/reAAAq/UniXNU-umi/blob/3eb72578597d2ca16471b172d45eddc096a34a04/bringup/tools/audit_umi_smp.py#L23-L39)检查每个核心的硬件编号。这里沿用 M9 的真机编号 0x700 和 SMC，虚拟机使用 7 和 HVC。
- [Apple XNU 的 ARM64 启动代码](https://github.com/apple-oss-distributions/xnu/blob/xnu-12377.121.6/osfmk/arm64/start.s)用于对照早期异常入口和开启 MMU 的时序。[Linux ARM64 页表定义](https://github.com/torvalds/linux/blob/master/arch/arm64/include/asm/pgtable-hwdef.h)用于交叉核对页表权限位。

## 在电脑上复查

沿用 [M7 的本地构建环境](umi-memory.md)。这些命令不会重启手机。

```sh
python3 tools/probe_efi_memory.py --umi "$UMI" --firmware "$QEMU_EFI" --mmu-test
python3 tools/build_loader.py --umi "$UMI" --darwin "$DARWIN" --headers "$HEADERS" --mmu-test
python3 tools/pack_menu.py --umi "$UMI" --mu "$MU" --mmu-test
python3 tools/build_loader.py --umi "$UMI" --darwin "$DARWIN" --mmu-test \
    --check-menu out/umi26-ram-m10/menu.payload
python3 -m unittest discover -s tests
```

| 八核 QEMU 与 EDK2 场景 | 观察结果 |
| --- | --- |
| 6 GiB 内存，目标区空闲 | M10-00-5，五次心跳和退出均正常 |
| 2 GiB 内存，目标区不存在 | M10-02-0，未启动核心 7 |
| 6 GiB 内存，EFI 占用目标区 | M10-02-0，未启动核心 7 |
| 核对完页表后撤销第二个代码地址 | M10-15-0，捕获异常，没有有效心跳 |

撤销映射只在[虚拟机测试程序](../tests/umi26_efi_exchange.c)中进行。状态码沿用 [M9](umi-heartbeat.md)，15 还包括页表或退出证据不符，18 还包括页表回读失败。即使有五次心跳，只要状态码非零，测试仍然失败。[接收器](../tools/read_umi_report.py)用 `--mmu-test` 选择 UMI26M10，拒绝其他版本的回执。安卓恢复单独核验。

## 仍要验证的内容

这次只测试了短时间的低地址映射。XNU 使用的高地址内核页表、启动参数、缓存和中断环境还需要在手机上分别验证。可对照[电脑上由核心 0 监控 XNU 启动的记录](ram-paired.md)。
