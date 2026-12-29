# M9 独立 ARM64 程序和心跳

**M9 用固定的小程序验证核心 7 能否从申请区取指、运行、报告进度并退出。** [M8](umi-exchange.md) 的程序一直在 EFI 内运行。M9 在 EFI 中完成入口检查，随后跳到另一块内存。两版都没有启动 XNU，也不包含系统卷。

## 怎样判断程序真的跑起来了

[小米 10 加载器](https://github.com/EndermanV/hackios-xnu-kernel-umi/blob/eeb043a4fc41fd995aa87db2543250cc0dbde613/devices/xiaomi-mi-10/loader/loader.c#L829-L867)先建立第二颗核心的异常入口，再把执行权交给目标程序。[UniXNU-umi](https://github.com/reAAAq/UniXNU-umi/blob/3eb72578597d2ca16471b172d45eddc096a34a04/bringup/tools/audit_umi_smp.py#L23-L39)核对各核心的硬件编号与启动接口。M9 沿用这些检查思路。小米 10 使用 0x700 和 SMC，QEMU 使用 7 和 HVC。

[核心 0](../loader/umi26_heartbeat.h)先检查原来的 2 GiB 窗口仍然空闲，然后只向 UEFI 申请两个 16 KiB 页。其他内存仍由固件管理。

| 区域 | 地址 | 用途 |
| --- | --- | --- |
| 程序页 | 0x103000000 | 申请为 EfiLoaderCode，检查内存表和写入映射，复制固定程序并逐字节回读 |
| 通信页 | 0x140000000 | 申请为 EfiLoaderData，分开存放核心 0 的确认和核心 7 的报告 |

1. [核心 7 的 EFI 入口](../loader/umi26_m9_code.h)设置本地异常向量，核对运行级别、核心编号和地址转换状态，完成指令缓存同步并跳转到固定位置。
2. 独立程序在第一条指令用 ADR 取得自己正在执行的地址。程序不依赖 EFI 服务、栈、外部符号或动态加载器。收到的启动参数只作为本轮标记，不作为地址。
3. 核心 7 按计时器频率每隔至少约 100 毫秒发布一次心跳。核心 0 每次核对程序地址、标记、核心编号、EL1、心跳序号和时间戳，然后写回确认。核心 7 等到确认后才开始下一轮。
4. 第五个心跳得到确认后，程序写入退出标记并请求 CPU_OFF。核心 0 连续两次确认下线，清理使用过的字节，释放两页并复查空闲状态。只有全部通过才报告成功。

一旦启动请求被接受，缺少退出标记或下线证明时就保留页面直至重启。核心 0 用三秒计时和 3000 次轮询限制等待，不能保证固件调用卡死时一定能自动恢复。异常向量的退出路径不会写正常完成标记。

## 如何读结果

电脑端只读取本次测试的状态和已核对的心跳数。核心 0 在手机上逐次检查心跳，USB 在测试结束后提供一条摘要。电脑没有实时接收每个心跳，也不接收测试地址、设备标识或原始内存。

| 回执或状态 | 含义 |
| --- | --- |
| M9-00-5 | 五次心跳、退出、下线、释放和复查全部完成 |
| 01 至 08 | [固件、分配和回收状态](umi-memory.md) |
| 10 至 13 | 运行环境不符、目标忙、地址映射不符、唤醒请求被拒绝 |
| 14 或 15 | 心跳等待超时，或心跳及退出数据不符合预期 |
| 16 或 17 | 缺少正常退出或下线信号，或查询核心状态失败 |
| 18 | 代码或通信区初始值回读失败 |

## 在电脑上复查

沿用 [M7 的本地环境](umi-memory.md)。以下命令只生成和检查本地文件。M9 输出到 out/umi26-ram-m9。重新打包时外层压缩时间字段可能改变，每次发送前应重新核对本次镜像。

```sh
python3 tools/probe_efi_memory.py --umi "$UMI" --firmware "$QEMU_EFI" --heartbeat
python3 tools/build_loader.py --umi "$UMI" --darwin "$DARWIN" --headers "$HEADERS" --heartbeat
python3 tools/pack_menu.py --umi "$UMI" --mu "$MU" --heartbeat
python3 tools/build_loader.py --umi "$UMI" --darwin "$DARWIN" --heartbeat \
    --check-menu out/umi26-ram-m9/menu.payload
python3 -m unittest discover -s tests
```

八核 QEMU 加载 EDK2 后，正常配置收到 M9-00-5，内存不足、程序占用目标区两种配置都返回 M9-02-0。[23 组监控测试](../tests/umi26_heartbeat.c)另外覆盖错误地址、重复标记、跳号、过早和未来时间戳、缺少退出确认、下线失败、执行限制及回收失败。原有 U6、M7、M8 的 EFI 文件与之前实测的文件逐字节一致。

[电脑接收器](../tools/read_umi_report.py)用 --heartbeat 选择 UMI26M09，--watch-android 单独检查同一台手机是否完成了新的安卓启动。该工具不会发起重启。M9 成功也无法证明 16 KiB 内核页表已在手机上切换、内核中断正常或 iOS 应用可用。
