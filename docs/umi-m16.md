# 小米 10 · M16 启动线程与延时唤醒

[上一轮](umi-m15.md)验证了五次定时器中断。这次让 XNU 自己安排定时任务。启动线程先休眠，另一个工作线程运行后将它唤醒。只有原来的启动线程恢复执行，实验才能通过。

## 小米 10 标准版实测

**真机返回 `M16-00-6-1`，同一台手机已自动回到安卓。** 本轮用直接链接版临时启动一次，没有刷写分区。工作线程执行了一次，启动线程已恢复运行。核心 7 随后下线，2 GiB 内存通过释放和归属复查。

| 距测试开始 | 电脑观察到的事件 |
| ---: | --- |
| 14.5 秒 | Fastboot 接受临时启动 |
| 29.3 秒 | 发现 M16 诊断接口 |
| 30.1 秒 | 收到成功回执 |
| 136.2 秒 | 同一台手机重新连接 ADB |
| 146.5 秒 | 启动标识已改变，安卓报告开机完成 |

上表包含连接和轮询时间。真机只测了正常唤醒，未测持续调度、超时故障或系统卷挂载。后续需要检查多轮唤醒是否会丢失、重复或超时。

## 判断标准

1. [启动探针](../tools/probe_xnu_scheduler.py)在单核虚拟机跟踪创建结果、上下文切换和 ARM64 当前线程寄存器。两种链接方式各测 2,047 和 6,335 MiB，四组都看到了启动线程获得执行、调度线程创建、延时任务排队。观察到排队时还不能确认工作线程执行过。
2. [M16 内核测试](../kernel/umi26_m16.h)由物理核心 7 执行，XNU 只看到一个逻辑核心。启动线程在开启中断后安排 50 毫秒延时任务并等待，超时为 1 秒。要求回调只执行一次，运行在另一个线程中，且不处于中断上下文。必须由它成功唤醒原线程，后者确认发生过上下文切换并释放任务。
3. 启动线程在同一段时间内核对 27 号中断和 XNU 时钟处理次数，两者必须相同且非零。退出时恢复本地中断和定时器设置。遇到意外中断则结束该中断并直接走失败退出路径。
4. [核心 0](../loader/umi26_m12.h)保持在 EFI 中，两次确认核心 7 下线，再检查[结束记录](../loader/umi26_m16_check.h)、释放 2 GiB 内存并复查。无法确认下线时不会提前释放内存。监控最长约 10 秒。电脑只接受 `M16-00-6-1` 为成功，还会单独检查同一台手机的安卓启动标识和开机完成状态。

## 这次发现的问题

- [XNU 启动顺序](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/osfmk/kern/startup.c#L635-L867)允许创建调度线程后先返回。首次实验误把创建和实际运行当成同一件事。现在跨越完整的阻塞和唤醒区间检查切换次数。[HakiOS 的心跳](https://github.com/oosexgang/hakios-xnu-kernel/blob/af2c28996adea7dabcc63fe323a8170e1e8b9dd3/arch/arm64/kernel/loader_return.c#L905-L1005)初始化时直接调用一次，之后才依靠延时队列。M16 不直接调用工作函数。
- 故意把工作推迟到 2 秒后，最初得到的是 `16-6-0`。虚拟机指令跟踪显示 [IOService](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/iokit/Kernel/IOService.cpp#L5393-L5412) 尝试枚举尚未注册的 IOMedia，进入 [applyToInstances](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/libkern/c%2B%2B/OSMetaClass.cpp#L1146-L1154) 后发生异常。现在仅在 M16 本地构建副本中检查空指针，缺少该类时提前返回，保留原有隐藏状态。复测触发同一条发布路径，没有进入空对象枚举，启动线程正常超时并取消任务。这不提供存储驱动。
- 屏幕仍由核心 0 管理。M16 传给 XNU 的 48 字节视频参数全零，打包、核心 0 启动前和 XNU 早期检查三处核对。虚拟机另用 QEMU 8.2.2 插件观察核心 7 从内核加载区或高地址执行时的数据读写。正常和超时两次均只看到测试内存和虚拟中断控制器，未观察到显存访问。该观测不能证明真机存在硬件内存隔离。

## 电脑复测

| 八核 QEMU 场景 | 结果 | 核验 |
| --- | --- | --- |
| 直接链接 | `00-6-1` | 1,019,021 个计时单位，约 53.1 毫秒，工作线程执行一次 |
| 合并链接 | `00-6-1` | 1,021,182 个计时单位，约 53.2 毫秒，工作线程执行一次 |
| 任务晚于等待期限 | `26-6-0` | 1 秒到期，任务成功取消并释放，工作线程未执行，核心 7 下线 |
| 内存不足、地址被占用 | `02-0-0` | 两种情况均未启动内核 |
| 随机数服务不可用 | `20-0-0` | 未启动内核 |

计时频率为 19.2 MHz。表中记录的是一次模拟中从安排任务前到回调入口的间隔。真机 USB 只回传汇总结果。状态 26 表示调度或唤醒检查失败，具体原因要结合测试场景。小米 10 版内核与实际 EFI 入口另在无中断控制器的单核模拟器中测试，得到预期状态 22，停在 SMC 下线指令之前。重新编译 U6 及 M7 到 M15 的 EFI 均与本地原版逐字节一致。

## 范围和复查

这里验证的是 XNU 12377.121.6 的短时线程调度。M16 在允许中断后执行测试，在信任缓存和用户空间启动前结束。单核基线仍确认 [Image4 和 AMFI 未注册](ram-trust.md)。完整扩展接口链接仍缺 67 个导出项。当前没有系统卷、可安装镜像、Apple 账户或 App Store 测试结果。

沿用[本地独立链接步骤](ram-paired.md)和已重建的 [DriverKit 头文件](driverkit.md)，构建脚本从实验目录的 `rebuilt-1` 读取。对真机配置使用 `--m16`，虚拟机配置使用 `--m16 --paired`。两者分目录构建。M16 和 PAIRED16 指向各自的 report/standalone，VIRT 指向原单核基线目录。以下命令只在电脑上运行。单核跟踪到达信任缓存入口时以状态 3 报告服务缺失。

```sh
python3 tools/probe_xnu_scheduler.py "$VIRT" --loader out/umi26-xnu-probe/loader.efi
python3 tools/probe_efi_m12.py --umi "$UMI" --firmware "$QEMU_EFI" --kernel "$PAIRED16/direct.macho" --m16
python3 tools/probe_efi_m12.py --umi "$UMI" --firmware "$QEMU_EFI" --kernel "$PAIRED16/combined.macho" --m16 --quick
python3 tools/build_loader.py --umi "$UMI" --darwin "$DARWIN" --headers "$HEADERS" --m16 "$M16/direct.macho"
python3 tools/probe_m13_umi.py --kernel "$M16/direct.macho" --loader out/umi26-ram-m16/loader.efi --m16
python3 tools/pack_menu.py --umi "$UMI" --mu "$MU" --m16
python3 tools/build_loader.py --umi "$UMI" --darwin "$DARWIN" --check-menu out/umi26-ram-m16/menu.payload
python3 -m unittest discover -s tests
```

[电脑回执工具](../tools/read_umi_report.py)用 `--m16` 查询 UMI26M16，不发起重启。仓库不包含镜像、第三方源码副本、生成的头文件或设备原始日志。
