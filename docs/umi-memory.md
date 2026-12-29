# 小米 10 的 M7 内存预留测试

**这份菜单只测试一段 2 GiB 内存的申请与释放。** 早先中文菜单显示的 6336 MiB 是当时最大连续空闲区的估计。它没有告诉电脑那段内存的起点，也不能保证内核可以独占其中任意一段。

## 小米 10 标准版实测

使用提交 `4a933e2` 对应的 M7 菜单临时启动一次。电脑通过 USB 收到 `M7-0`，确认固件允许申请预定的 2 GiB，归属变化和释放后的状态均符合预期。随后同一台设备重新连接 ADB，安卓开机完成，启动标识已改变。全程没有刷写分区。

| 电脑观察到的事件 | 距 Fastboot 确认临时启动 |
| --- | ---: |
| 识别 M7 的 USB 接口 | 12.5 秒 |
| 收到 M7-0 | 13.1 秒 |
| 同一台手机重新连接 ADB | 120.6 秒 |
| 确认安卓开机完成 | 129.3 秒 |

从请求安卓重启到确认恢复约 141.8 秒。时间包含电脑轮询延迟。M7 只验证了正常返回路径。此次未测试内核卡死恢复，也未验证其他内存容量或其他设备。

## 为什么要复查三次

[小米 10 的加载器](https://github.com/EndermanV/hackios-xnu-kernel-umi/blob/eeb043a4fc41fd995aa87db2543250cc0dbde613/devices/xiaomi-mi-10/loader/loader.c#L3051-L3108)在 UEFI 继续运行时为内核申请整段页面。[UniXNU-umi 的诊断代码](https://github.com/reAAAq/UniXNU-umi/blob/3eb72578597d2ca16471b172d45eddc096a34a04/overlay/Platforms/Xiaomi/umiPkg/Application/UmiMemoryDiag/RamProbe.c#L198-L241)还检查范围，并在测试完成后释放。M7 采用独立实现，没有移植其内存写入测试。

[本地诊断代码](../loader/umi26_memory.h)采用与[模拟内核](ram-paired.md)相同的小窗口，起点为 0x100000000，长度为 0x80000000。若将来用于 XNU，需扣除末尾 1 MiB 日志，可用 2047 MiB。[安卓设备树的静态检查](pmap.md)无法证明这个地址每次启动都可用，因此每次都要重新核对固件内存表。

1. 读取本次启动的 UEFI 内存表。目标区间必须完整落在一条普通空闲记录内，不能与任何其他记录交叠。不拼接、不换地址、不缩小后重试。
2. 通过 AllocateAddress 申请 524288 个 4 KiB 页面。核对返回地址，再次读表，确认整段已标为 EfiLoaderData。
3. 使用原始地址和页数释放，再读表确认整段恢复空闲。即使中间读表失败，也会对已按指定地址成功申请的页面执行一次释放。固件如果返回其他地址，则停止，避免释放来源不明的区域。

测试程序不读写目标区内容，不会唤醒核心 7，也不加载 XNU。固件会管理自己的分配记录。成功仅证明这次申请和释放流程正常，不能证明缓存一致性、物理内存读写、DMA 隔离或安卓恢复。

## 读数

M7 在中文菜单顶部显示状态码。电脑接收器只查询固定测试接口 UMI26M07 上的 umi26-report。这个接口名不能证明手机身份。安卓恢复需另查同一台手机的开机状态和启动标识。

| M7 状态码 | 含义 |
| --- | --- |
| 0 | 成功申请，类型变化正确，释放后恢复空闲 |
| 1 | 初始内存表或固件接口不符合要求 |
| 2 | 目标范围不可用，或无法由一条记录完整覆盖 |
| 3 | 固件拒绝分配 |
| 4 | 返回地址与请求不符，无法确认释放 |
| 5 | 中间未确认归属，释放后已确认恢复 |
| 6 | 固件报告释放失败 |
| 7 | 释放后未能确认恢复空闲 |
| 8 | 未执行或结果无效 |

## 电脑复查

使用本地 QEMU 8.2.2、Ubuntu 的 AArch64 EDK2 2024.02-2ubuntu0.10 和 Clang。虚拟机只挂载临时只读 FAT 目录。[测试入口](../tests/umi26_efi_memory.c)在固件内运行相同的申请与释放函数，输出自身位置及状态码。它没有运行整份手机菜单。

| 虚拟机内存 | EFI 程序实际位置 | 结果 |
| --- | --- | --- |
| 2 GiB | 目标区外 | 2，目标区超出虚拟机内存 |
| 6 GiB | 目标区内 | 2，程序本身占用目标区的一部分 |
| 6 GiB | 目标区外 | 0，申请、复查和释放成功 |

沿用[启动器环境](loader.md)，QEMU_EFI 指向本地的 QEMU_EFI.fd。以下命令只在电脑上执行。M7 独立输出到 out/umi26-ram-m7，不覆盖 U6。

```sh
python3 tools/probe_efi_memory.py --umi "$UMI" --firmware "$QEMU_EFI"
python3 tools/build_loader.py --umi "$UMI" --darwin "$DARWIN" --headers "$HEADERS" --memory-test
python3 tools/pack_menu.py --umi "$UMI" --mu "$MU" --memory-test
python3 tools/build_loader.py --umi "$UMI" --darwin "$DARWIN" --memory-test \
    --check-menu out/umi26-ram-m7/menu.payload
python3 -m unittest discover -s tests
```

[接收器](../tools/read_umi_report.py)增加了 --memory-test 选项。它只查询，不会发送镜像、重启手机或写分区。测试报告保存于本地。连接中断或固件卡住时可能需要手动恢复。
