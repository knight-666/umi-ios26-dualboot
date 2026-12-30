# M14 核心 7 的单次定时器中断

**小米 10 真机和八核虚拟机均返回 `M14-00-5-1`。** 第 5 阶段表示实验 XNU 配置好本地定时器中断，最后的 1 表示完成一次处理。此实验在启动调度器之前结束。没有加载苹果系统卷，无法据此判断完整 iOS 或应用能否运行。

## 小米 10 标准版实测

本轮使用[提交 7f66852](https://github.com/knight-666/umi-ios26-dualboot/commit/7f6685245f6a1b3efef899fee308f5811a21838d)对应的直接链接版，在真机上临时启动一次，未刷写分区。核心 7 收到了 27 号中断，处理期间调用 XNU 的 `rtclock_intr`。中断入口次数、内核定时器计数增量和处理完成次数均为 1。定时器和本地中断设置通过恢复检查。核心 0 两次确认核心 7 已关闭，核对最终记录后归还并复查了 2 GiB 内存。

| 距测试开始 | 电脑观察到的事件 |
| ---: | --- |
| 14.3 秒 | Fastboot 接受临时启动 |
| 28.8 秒 | 发现 M14 诊断接口 |
| 29.5 秒 | 读取到 `M14-00-5-1` |
| 134.5 秒 | 同一台手机重新连接 ADB |
| 146.7 秒 | 确认启动标识已改变，安卓报告开机完成 |

USB 回执是核心 0 汇总的结果，电脑没有直接测量中断延迟。约 10 毫秒是定时器的设定间隔。检查通过说明中断没有早于设定时间，并且在 1 秒内到达。单次成功还无法证明定时器能连续工作或调度器能正常切换线程。

## 为什么要实际触发中断

[M13](umi-m13.md) 观察到计数器在走，但虚拟定时器处于关闭状态。另一个容易误读的结果是 GICR_WAKER 的两位都为零。[Arm 寄存器说明](https://support.arm.com/documentation/ddi0601/2026-09/External-Registers/GICR-WAKER--Redistributor-Wake-Register)列出了非安全访问恒读零的情况。M14 因此直接检查中断是否进入内核，处理后是否返回。

## 通过条件

1. [核心 7](../kernel/umi26_m14.h)核对运行级别、19.2 MHz 计数频率、核心编号、内核启动进度和定时器空闲状态。检查分发器、目标核心寄存器和当前中断状态。预先占用、已挂起或无法安全设置时放弃测试。
2. [本地中断配置](../kernel/umi26_m14_gic.h)保存虚拟定时器中断 27 的使能状态和优先级。真机版本不写共享分发器、唤醒寄存器和中断分组。八核虚拟机的中断控制器初始状态不同，仅虚拟机版可以临时改变本核心的休眠状态和中断 27 的分组。
3. 临时为中断入口分配独立的栈并登记启动线程，把定时器设在 192000 个计数之后，约 10 毫秒。处理函数核对中断号、[定时器条件与屏蔽位](https://arm.jonpalmisc.com/latest_sysreg/AArch64-cntv_ctl_el0)、中断上下文和到期时间，调用 XNU 的 `rtclock_intr`，随后结束中断。入口次数、XNU 内部定时器计数增量和处理完成次数都必须为 1。
4. 核心 7 屏蔽中断，恢复栈、线程、定时器和本地中断设置，核对寄存器后请求下线。核心 0 必须两次确认核心 7 下线，再[核对最终记录](../loader/umi26_m14_check.h)和内核页表。释放并复查 2 GiB 窗口后才能返回成功。无法确认下线则保留窗口至重启。

处理顺序参考[小米 10 和 10S 的驱动对照](ram-irq.md)以及 [HakiOS common 的定时器处理入口](https://github.com/oosexgang/hakios-xnu-kernel/blob/af2c28996adea7dabcc63fe323a8170e1e8b9dd3/arch/arm64/kernel/gic_v3_irq.c#L316-L358)。本实验不支持处理其他设备的业务中断。固件拒绝访问、寄存器读取卡住或异常入口失效时，即使有超时检查也可能需要手动重启。

## 电脑测试记录

| 测试 | 结果 |
| --- | --- |
| 八核 QEMU、EDK2、GICv3、6 GiB，分别用直接链接和合并链接的内核 | 均返回 `M14-00-5-1` |
| 保留虚拟定时器计时，屏蔽中断输出 | `M14-23-5-0`。等待超时，确认下线并释放内存，没有误报成功 |
| 内存不足或地址冲突 | 均返回 `M14-02-0-0` |
| 启动随机数服务不可用 | `M14-20-0-0` |
| 使用小米 10 版 EFI 中的实际入口和实验内核，在无中断控制器的单核模拟器上运行 | 第 4 阶段返回状态 22，计数 0，到达 SMC 下线调用之前。此环境无法测试手机中断送达和实际下线 |

单核模拟测试只检查条件不足时的退出路径。八核结果来自虚拟机自带的中断控制器和定时器。主机单元测试另外覆盖记录损坏、过早到期、重复计数、部分写入失败和恢复检查。重新构建 U6 和 M7 至 M13 的 EFI，与本地保存的对应版本逐字节相同。

## 回执与复查

状态 22 表示前置检查或设置未通过，23 表示中断未按预期完成，24 表示恢复校验失败。计数 2 表示至少两次。其余通用状态沿用 [M12](umi-m12.md)。仅 `M14-00-5-1` 表示成功。回到安卓需另行核对设备、启动标识和开机完成状态。

沿用[独立链接步骤](ram-paired.md)。小米 10 配置选择 `--m14`，虚拟机配置选择 `--m14 --paired`，各自在新目录链接。下方 M14 与 PAIRED14 分别指向这两份本地构建的 report/standalone。命令仅在电脑运行。

```sh
python3 tools/probe_efi_m12.py --umi "$UMI" --firmware "$QEMU_EFI" --kernel "$PAIRED14/direct.macho" --m14
python3 tools/probe_efi_m12.py --umi "$UMI" --firmware "$QEMU_EFI" --kernel "$PAIRED14/combined.macho" --m14 --quick
python3 tools/build_loader.py --umi "$UMI" --darwin "$DARWIN" --headers "$HEADERS" --m14 "$M14/direct.macho"
python3 tools/probe_m13_umi.py --kernel "$M14/direct.macho" --loader out/umi26-ram-m14/loader.efi --m14
python3 tools/pack_menu.py --umi "$UMI" --mu "$MU" --m14
python3 tools/build_loader.py --umi "$UMI" --darwin "$DARWIN" --check-menu out/umi26-ram-m14/menu.payload
python3 -m unittest discover -s tests
```

[主机回执工具](../tools/read_umi_report.py)使用 `--m14` 只查询 UMI26M14，不发起重启。
