# M18 · 两个 XNU 工作线程交替唤醒

**小米 10 标准版的 M18 真机结果待验证。** [M17](umi-m17.md) 在手机上完成了一分钟的单任务测试。本轮把一次等待改成两个工作线程接力，计划持续至少五分钟。保留安卓启动路径，核心 0 留在 EFI 监控，只有核心 7 执行精简版 XNU 12377.121.6。两个工作线程共用一个逻辑处理器。

## 每轮如何判断成功

1. 启动线程向 XNU 的 [HIGH 和 KERNEL 两个任务组](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/osfmk/kern/thread_call.c#L570-L588)各提交一次延时任务，然后阻塞。奇数轮 HIGH 先执行，偶数轮 KERNEL 先执行。
2. [第一个工作线程](../kernel/umi26_m18.h)在 250 毫秒到 500 毫秒之间留下本轮标记。另一个线程在 500 毫秒后核对标记。它必须与第一个线程、启动线程都不同，且在允许中断的线程环境中。核对通过后才能唤醒启动线程。
3. 启动线程分别等待两个回调结束。每轮必须在 2 秒内完成，启动线程的切换计数必须增加。定时器中断数和 XNU 的时钟处理数必须相符。
4. [核心 0](../loader/umi26_m18_check.h)逐轮核对次序、时刻和计数，连续 5 秒无进展或监控达到 330 秒就停止等待。只有确认核心 7 下线后才可释放该内存窗口。正常退出后再核对全部 600 条记录和汇总，检查内存回收。安卓开机状态由电脑独立检查。

成功回执前缀为 `M18-00-6-600`，代表完成 600 轮、两组任务各执行 600 次。接下来的五个十六进制数依次表示运行毫秒数、监控毫秒数、中断次数、启动线程切换增量、最大延迟。5 分钟的 19.2 MHz 计数已超出 32 位，前两个字段改成整毫秒，最大延迟仍按 19.2 MHz 换算，统计两个任务中最晚的一次。中途退出只报告已完成轮数。

## 电脑实测

八核 QEMU 完整长测返回 `00-6-600`。内核历时 **301.042 秒**，核心 0 监控了 301.439 秒。记录 1,203 次定时器中断，启动线程切换计数增加 1,200，最大回调延迟为 9.863 毫秒。

独立指令跟踪记录了 1,200 次排队、1,200 次工作回调和 1,200 次取消或等待结束。观察到 2,417 次常规切换入口和 6,608 次栈移交入口，工作回调之间缺少切换证据的次数为 0。这些入口涵盖其他调度活动，不能直接当成启动线程的切换次数。跟踪未进入 `panic`、`trust_cache_runtime_init` 或 `bsd_init`。

第一次长测的执行跟踪只统计了 `Switch_context`，有 597 次回调在两次回调入口之间没观察到该函数。检查 [XNU 调度路径](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/osfmk/kern/sched_prim.c#L3128-L3158)发现，线程还可以移交原来的内核栈。补充观察 `machine_stack_handoff` 后重新测试，仍要求任意相邻两次工作回调之间都出现线程切换。这个独立跟踪只用于 QEMU。

| 八核虚拟机短测与故障注入 | 预期且实际返回 |
| --- | --- |
| 正常交替 600 轮，时间间隔缩小为十分之一 | `00-6-600` |
| 第 8 轮第二个任务超过等待时限，队列取消成功 | `26-6-007` |
| 第 8 轮传入上一轮的标记，拒绝唤醒 | `26-6-007` |
| 核心 7 停止推进，核心 0 保留内存等待重启 | `28-6-007` |
| 内存不足或加载地址冲突，两种场景 | `02-0-000` |
| 没有启动随机数 | `20-0-000` |
| 核心 7 下线后修改已经接收的记录 | `27-6-600` |

小米 10 版通过镜像、菜单和无中断控制器退出检查。模拟缺少 GIC 时返回 22，停在请求下线的固件调用前。U6 至 M17 的 12 份旧版 EFI 重新构建后与旧产物逐字节一致。

## 复查方法

按[独立链接流程](ram-paired.md)使用 `--m18` 和 `--m18 --paired`，分别指定小米 10 版、虚拟机版的本地独立链接目录。指令跟踪需要 QEMU 8.2。以下命令只在电脑执行。

```sh
python3 tools/probe_efi_m12.py --umi "$UMI" --firmware "$QEMU_EFI" --kernel "$PAIRED18/direct.macho" --m18
python3 tools/probe_efi_m12.py --umi "$UMI" --firmware "$QEMU_EFI" --kernel "$PAIRED18/direct.macho" --m18 --soak --trace-workers
python3 tools/build_loader.py --umi "$UMI" --darwin "$DARWIN" --headers "$HEADERS" --m18 "$M18/direct.macho"
python3 tools/probe_m13_umi.py --kernel "$M18/direct.macho" --loader out/umi26-ram-m18/loader.efi --m18
python3 tools/pack_menu.py --umi "$UMI" --mu "$MU" --m18
python3 tools/build_loader.py --umi "$UMI" --darwin "$DARWIN" --check-menu out/umi26-ram-m18/menu.payload
python3 -m unittest discover -s tests
```

## 离启动系统还差什么

测试在信任缓存和 BSD 初始化之前结束。完整扩展接口链接仍缺 67 项，[Image4 与 AMFI](ram-trust.md) 仍未注册。[存储调查与只读测试盘](umi-storage-roadmap.md)单独记录。M18 没有挂载苹果系统卷，不能用于安装 iOS 26、登录 Apple 账户或运行应用。公开仓库仅提供代码、说明和汇总数据。
