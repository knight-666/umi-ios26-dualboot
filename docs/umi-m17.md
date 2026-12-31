# 小米 10 · M17 连续线程切换与定时唤醒

[M16](umi-m16.md) 在真机验证了一次唤醒。M17 让启动线程连续等待 600 次，每轮由 XNU 调度一个工作线程将它唤醒。手机设定的延时依次为 50、100、150 毫秒，重复 200 组，总计至少 60 秒。另设一个只在虚拟机中启用的长测模式，延时增加到原来的 5 倍，总计至少 300 秒。

## 怎么判断真的运行了

- [核心 7](../kernel/umi26_m17.h) 运行实验 XNU 12377.121.6，只向 XNU 提供一个逻辑处理器。启动线程用同一个延时任务重复排队，每次携带不同的标记。工作函数必须在另一个线程执行，且不在中断上下文中。重复、提前、标记过期或唤醒失败都不能通过。每轮等待上限为 2 秒。
- 启动线程恢复后确认上一轮工作已结束、自己的切换计数增加，且 27 号定时器中断次数和 XNU 时钟处理次数相符。它先写时间与计数，再发布序号。每轮独占一条 64 字节记录。600 轮通过代表 600 次阻塞与恢复。期间还会有其他调度活动，切换计数可能高于 600。
- [核心 0](../loader/umi26_m12.h) 留在 EFI，独立计时，按序核对记录。启动阶段前进或新增有效记录才刷新无进展计时。连续 5 秒无进展或超过总时限就停止等待。手机总时限约 90 秒，虚拟机长测约 330 秒。确认核心 7 下线两次后，核心 0 会再检查所有记录和汇总值，最后释放并复查 2 GiB 内存。无法确认下线时保留内存到重启。
- [只读回执](../tools/read_umi_report.py) 成功前缀为 `M17-00-6-600`。后面五个八位十六进制数分别是测试历时、监控历时、各轮定时器中断总数、各轮启动线程切换增量之和、最迟一次回调超出设定时间的时长。时间字段按 19.2 MHz 换算。回执没有设备标识、内核地址或任务内容。安卓是否开机由电脑另行判断。

## 八核虚拟机与故障复测

| 场景 | 返回值 | 结果 |
| --- | --- | --- |
| 直接链接，600 轮 | `00-6-600` | 调度历时 61.166 秒，604 次定时器中断，启动线程切换计数增加 1,200，最大回调延迟约 9.47 毫秒 |
| 合并链接，5 分钟长测，600 轮 | `00-6-600` | 调度历时 301.086 秒，603 次定时器中断，启动线程切换计数增加 1,200，最大回调延迟约 5.17 毫秒 |
| 第 8 轮故意晚于期限 | `26-6-007` | 确认已到超时时间，取消排队中的任务，仅前 7 轮通过 |
| 第 8 轮携带上一轮的标记 | `26-6-007` | 错误回调未被接受，未唤醒启动线程 |
| 第 8 轮前让核心 7 停住 | `28-6-007` | 核心 0 等待 5 秒后报告超时，未提前释放内存 |
| 下线后破坏第 2 条记录 | `27-6-600` | 计数已满，复查仍判失败 |
| 内存不足或地址冲突 | `02-0-000` | 两种情况均阻止内核启动 |
| 缺少随机数服务 | `20-0-000` | 阻止内核启动 |

另一次直接链接版测试使用 [QEMU 指令跟踪插件](../tests/umi26_tcg_m17.c) 统计核心 7 真正执行的函数入口。排队、工作回调、取消或等待函数各执行 600 次。进入工作回调之前，每轮都观察到至少一次 `Switch_context`，整个区间共进入该函数 2,416 次。这一统计包括其他线程，与只统计启动线程的增量范围不同。该轮没有进入 panic、信任缓存初始化或 BSD 启动入口。

故障注入只编入虚拟机。另一次直接链接版的模拟用 QEMU 插件观察核心 7 从内核加载区和高地址发起的数据读写，未观察到测试内存与虚拟中断控制器以外的访问。这不能代替真机硬件隔离。小米 10 版的实际 EFI 入口和内核在无中断控制器的单核模拟器中按预期返回状态 22，未写入调度记录。重新编译 U6、M7 到 M16 的 11 个 EFI 文件，结果与本地原版逐字节一致。

首次 5 分钟模拟在回执出现前结束。[UEFI 规范](https://uefi.org/sites/default/files/resources/UEFI_Spec_2_8_C_Jan_2021.pdf#page=146) 规定启动管理器加载应用时默认设置 5 分钟看门狗。它可能早于最后一次唤醒到期。复测仅在长测用的虚拟机中将这层时限设为 360 秒，核心 0 的 330 秒限制仍保留。手机没有启用这项更改。

重新链接 M16 的两个平台、两种内核时，差异集中在构建标识和启动注册符号的行号，从 131 变成 133。机器指令未变化。上面的 EFI 逐字节对比使用的是各版本原先保存的内核。

## 参考实现

- [小米 10 至尊版的内核记录](https://github.com/ClEirayiya/MI10U-ios26/blob/d7ed7c3eb49ef293559cb31c5b78ede7ccd3a3a0f90537cc04be37140a5fc582/logs/cas-rd12-kernel.txt#L20-L109) 里能看到心跳增加和多核上线。[HakiOS 心跳实现](https://github.com/oosexgang/hakios-xnu-kernel/blob/af2c28996adea7dabcc63fe323a8170e1e8b9dd3/arch/arm64/kernel/loader_return.c#L950-L1005) 会在初始化时主动执行一次，睡眠路径也会更新计数。M17 对每次延时任务分别检查实际线程和返回结果。
- [小米 10 标准版加载器](https://github.com/EndermanV/hackios-xnu-kernel-umi/blob/eeb043a4fc41fd995aa87db2543250cc0dbde613/devices/xiaomi-mi-10/loader/loader.c#L2443-L2479) 分别观察启动、心跳和结束。沿用监控核照看固件看门狗的做法，把总时限和无进展时限分开。
- [小米 10S 的长测记录](https://github.com/printlndarling/hakios-thyme/blob/c7364b09cd5414f0da9297d5c46e6a0ccfd910c7/devices/thyme/docs/official-ui-soak-60hz.md#L8-L55) 里计划运行 1,805 秒，实际约 1,929 秒。该项目使用不同的内核版本。本次同样把计划值、内核实际耗时和安卓恢复分开记录。
- [XNU 的延时任务接口](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/osfmk/kern/thread_call.h#L115-L144) 提供逐次传入参数的能力。只有在 [取消或等待上次调用结束](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/osfmk/kern/thread_call.c#L1413-L1452) 后才能进入下一轮。

## 测试边界

只测开机早期的单核调度与恢复，屏幕由核心 0 管理。测试在信任缓存初始化前结束，没有验证数小时的稳定性、多核并行、休眠、系统卷挂载或应用运行。[Image4 和 AMFI](ram-trust.md) 仍未注册，完整扩展接口链接仍缺 67 项。仓库不提供镜像或设备原始日志。

## 电脑复查

沿用[独立链接流程](ram-paired.md)和 [M16](umi-m16.md) 的本地头文件。在独立目录分别使用 `--m17` 和 `--m17 --paired` 编译两个版本。M17、PAIRED17 指向各自的 report/standalone。下列命令只在电脑上执行。

```sh
python3 tools/probe_efi_m12.py --umi "$UMI" --firmware "$QEMU_EFI" --kernel "$PAIRED17/direct.macho" --m17
python3 tools/probe_efi_m12.py --umi "$UMI" --firmware "$QEMU_EFI" --kernel "$PAIRED17/combined.macho" --m17 --soak
# 可选的指令跟踪需要 QEMU 8.2 和主机 C 编译器
python3 tools/probe_efi_m12.py --umi "$UMI" --firmware "$QEMU_EFI" --kernel "$PAIRED17/direct.macho" --m17 --quick --trace-workers
python3 tools/build_loader.py --umi "$UMI" --darwin "$DARWIN" --headers "$HEADERS" --m17 "$M17/direct.macho"
python3 tools/probe_m13_umi.py --kernel "$M17/direct.macho" --loader out/umi26-ram-m17/loader.efi --m17
python3 tools/pack_menu.py --umi "$UMI" --mu "$MU" --m17
python3 tools/build_loader.py --umi "$UMI" --darwin "$DARWIN" --check-menu out/umi26-ram-m17/menu.payload
python3 -m unittest discover -s tests
```
