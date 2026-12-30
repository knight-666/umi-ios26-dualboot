# M15 连续五次定时器中断与跨核心确认

**小米 10 真机和八核虚拟机均返回 `M15-00-5-5`。** [M14](umi-m14.md) 已在真机处理过一次中断。M15 让核心 7 重复设置五次虚拟定时器，每次都要等核心 0 核实这一轮的结果，再发起下一轮。

每次定时器请求约为 10 毫秒。中断处理和两个核心之间的确认也需要时间，因此整个序列不保证严格的 100 Hz。实验在启动调度器之前结束，不加载 iOS 系统卷。

## 小米 10 标准版实测

使用[提交 0b46e6d](https://github.com/knight-666/umi-ios26-dualboot/commit/0b46e6d00bc6c6b47ced811db9cfcee91c7b5840)对应的直接链接版，仅临时启动一次，未刷写分区。实验 XNU 在核心 7 上连续处理五次 27 号定时器中断。核心 0 在核心 7 在线时逐次核对并回复。中断入口次数、XNU 定时器计数增量和处理完成次数最终均为 5。

定时器和本地中断设置通过恢复检查。核心 0 两次确认核心 7 关闭，复查五条记录与运行中保存的内容一致，随后释放并复查 2 GiB 内存。

| 距测试开始 | 电脑观察到的事件 |
| ---: | --- |
| 14.2 秒 | Fastboot 接受临时启动 |
| 28.5 秒 | 发现 M15 诊断接口 |
| 29.2 秒 | 读取到 `M15-00-5-5` |
| 135.5 秒 | 同一台手机重新连接 ADB |
| 147.5 秒 | 确认启动标识已改变，安卓报告开机完成 |

电脑通过 USB 只收到核心 0 汇总的一条回执。五轮的具体耗时没有通过 USB 传出。表中时间包含固件启动、菜单、连接和电脑轮询，不能据此计算中断频率。

## 参考项目与取舍

| 依据 | 本次采用的做法 |
| --- | --- |
| [小米 10](https://github.com/JopangJovan/hackios-xnu-kernel-umi/blob/30cc789da2fab3bce00bdcc8b9d016ae9df4f9d7/xnu/files/osfmk/arm64/gic_v3_irq.c#L280-L335)和[小米 10S](https://github.com/printlndarling/hakios-thyme/blob/a667e598565976b555c731b045f7ee063ac15221/kernel/xnu/files/osfmk/arm64/gic_v3_irq.c#L280-L335) | 两份驱动内容相同。沿用 M14 验证过的 27 号中断和 XNU 的 `rtclock_intr` 处理路径。10S 项目报告的是 [iOS 16.5](https://github.com/printlndarling/hakios-thyme)，不能推定其整套驱动适配 iOS 26 |
| [HakiOS common](https://github.com/oosexgang/hakios-xnu-kernel/blob/af2c28996adea7dabcc63fe323a8170e1e8b9dd3/arch/arm64/kernel/gic_v3_irq.c#L319-L358)和[红米 K40](https://github.com/xiongnemo/hakios-alioth27/blob/7a72a4809f6b7bd17fe20ea57b1332deb6298a97/arch/arm64/kernel/gic_v3_irq.c#L319-L358) | 对照确认中断、进入内核时钟处理、结束中断的顺序。两者共享实现，不重复计算为独立证据 |
| [XNU 12377.121.6 的定时器处理](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/osfmk/arm/arm_timer.c#L92-L181) | 回调内可能重新计算截止时间。每轮先等回调返回、关闭定时器并检查上一轮中断已经结束，再重设下一轮 |
| [小米 10 至尊版 rd12 启动记录](https://github.com/ClEirayiya/MI10U-ios26/blob/main/logs/cas-rd12-kernel.txt#L103-L109) | 日志报告从核心 7 启动，随后通知调度器七个处理器已上线。[内核版本](https://github.com/ClEirayiya/MI10U-ios26/blob/main/logs/cas-rd12-kernel.txt#L706)也是 12377.121.6，[后续记录](https://github.com/ClEirayiya/MI10U-ios26/blob/main/logs/cas-rd12-kernel.txt#L2911-L2973)中有 SpringBoard 进程异常退出。本轮仍然只向 XNU 提供一个逻辑核心，保留核心 0 负责退回安卓 |

## 心跳怎么验证

[核心 7](../kernel/umi26_m15.h) 先检查上一次中断已不再挂起或处于活动状态，重新打开优先级门限，再设置定时器。每次都检查中断入口次数、XNU 内部计数增量和中断完成次数是否恰好增加 1。成功后把开始时间、经过的计数、中断号、定时器状态和三个计数写入独立记录，最后发布序号。

[核心 0](../loader/umi26_m12.h) 在核心 7 仍在线时逐条读取，验证时间顺序、到期范围、27 号中断和计数，再通过独立缓存行回复。每轮等待定时器和回复均有时间及次数限制。核心 0 的总监控时间约为 10 秒。两次确认核心 7 已下线后，还要将五条记录逐字比对并[核对内核最终计数](../loader/umi26_m15_check.h)。无法确认下线时保留整个内存窗口到重启。

## 电脑测试

| 测试场景 | 回执 | 观察到的行为 |
| --- | --- | --- |
| 八核 QEMU、EDK2、GICv3，直接链接和合并链接 | `M15-00-5-5` | 两种内核都通过五轮检查、下线和 2 GiB 内存回收 |
| 屏蔽第三次定时器中断 | `M15-23-5-2` | 只确认前两轮，中断等待超时后退出 |
| 核心 0 不回复第三次心跳 | `M15-25-5-2` | 核心 7 等待超时，退出并归还内存 |
| 五轮结束后破坏第二条记录 | `M15-25-5-5` | 即使计数为 5，最终复查仍拒绝通过 |
| 内存不足或加载地址冲突 | `M15-02-0-0` | 未启动 XNU |
| 缺少启动随机数服务 | `M15-20-0-0` | 未启动 XNU |

小米 10 版的实际 EFI 入口与内核还在不带中断控制器的单核模拟器上验证过。前置条件不满足时状态为 22，五条心跳记录和回复区均为空，程序走到 SMC 下线调用之前。该环境不能验证手机的中断送达。重新编译 U6 和 M7 到 M14 的 EFI，与本地留存的对应版本逐字节一致。

阶段 5 表示中断配置完成。最后一位是核心 0 按顺序核对并回复的轮数。仅 `M15-00-5-5` 表示成功。状态 25 代表握手或记录复查失败，其余状态沿用 [M14](umi-m14.md)。安卓恢复由电脑单独确认。

## 和线程调度的距离

当前心跳由中断测试循环发出。[XNU 启动代码](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/osfmk/kern/startup.c#L636-L704) 在更晚的阶段才会切换到启动线程、启动调度器并初始化延时任务。后续要分别确认启动线程获得执行、调度器运行，以及排队的回调实际被调用。此前[独立内核实验](ram-trust.md)遇到的 Image4 与 AMFI 注册问题仍需解决。

## 本地复查

沿用[独立链接方法](ram-paired.md)。真机配置选择 `--m15`，虚拟机配置选择 `--m15 --paired`，分别链接至不同目录。下方两个变量 M15 和 PAIRED15 分别指向本地构建的 report/standalone。下列命令只在电脑上执行。

```sh
python3 tools/probe_efi_m12.py --umi "$UMI" --firmware "$QEMU_EFI" --kernel "$PAIRED15/direct.macho" --m15
python3 tools/probe_efi_m12.py --umi "$UMI" --firmware "$QEMU_EFI" --kernel "$PAIRED15/combined.macho" --m15 --quick
python3 tools/build_loader.py --umi "$UMI" --darwin "$DARWIN" --headers "$HEADERS" --m15 "$M15/direct.macho"
python3 tools/probe_m13_umi.py --kernel "$M15/direct.macho" --loader out/umi26-ram-m15/loader.efi --m15
python3 tools/pack_menu.py --umi "$UMI" --mu "$MU" --m15
python3 tools/build_loader.py --umi "$UMI" --darwin "$DARWIN" --check-menu out/umi26-ram-m15/menu.payload
python3 -m unittest discover -s tests
```

[回执读取工具](../tools/read_umi_report.py)使用 `--m15` 查询 UMI26M15，不发起重启。
