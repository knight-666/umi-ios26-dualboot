# 核心 0 监控核心 7 启动 XNU

**电脑上的四种启动组合和两种故障各跑了三次，18 次结果均符合预期。** 这次让模拟的核心 0 负责判断启动有没有完成。小米 10 真机上仍只验证过[短程序与 USB 回传](umi-usb-report.md)，没有运行这份内核。

## 从实机项目学到什么

- [小米 10 至尊版 rd12 的实机记录](https://github.com/ClEirayiya/MI10U-ios26/blob/d7ed7c3eb49ef293559cb31c5b78ede7ccd3a3a0f90537cc04be37140a5fc582/logs/cas-rd12-kernel.txt#L14-L18)给出了 bootcpu=7 和 cpus=7。核心 0 请求启动 0x700，随后[内核请求唤醒其他核心](https://github.com/ClEirayiya/MI10U-ios26/blob/d7ed7c3eb49ef293559cb31c5b78ede7ccd3a3a0f90537cc04be37140a5fc582/logs/cas-rd12-kernel.txt#L102-L108)。这里只采用前一步。XNU 的设备树只列出一个逻辑核，参数为 bootcpu=7 cpus=1。核心 0 在 XNU 外监控。
- [小米 10 的加载器](https://github.com/EndermanV/hackios-xnu-kernel-umi/blob/eeb043a4fc41fd995aa87db2543250cc0dbde613/devices/xiaomi-mi-10/loader/loader.c#L2368-L2458)分开处理固件请求、核心到达信号和内核进度。本实验也分别检查这些信号。模拟器使用 7 和 HVC，小米 10 使用 0x700 和 SMC。两套配置不能混用。
- [标准版 UniXNU 的真机报告](https://github.com/reAAAq/UniXNU-umi/blob/3eb72578597d2ca16471b172d45eddc096a34a04/README.zh-CN.md#L5-L8)确认的是 iPadOS 17.7.11 设置向导。[至尊版 26.6.2 的记录](https://github.com/ClEirayiya/MI10U-ios26/blob/d7ed7c3eb49ef293559cb31c5b78ede7ccd3a3a0f90537cc04be37140a5fc582/docs/cas-ios26-status.md)仍有桌面进程崩溃。两者都不能证明标准版已能运行完整 iOS 26。

## 怎样判断成功

[测试工具](../tools/probe_paired.py)在 QEMU 8.2.2 的 virt 机器上创建 8 个虚拟核。核心 1 到 6 保持关闭。[核心 0 的小程序](../kernel/umi26_supervisor.inc)确认目标核已关闭，再通过 PSCI 启动它。核心 7 执行从本地指定版本 EFI 提取的 21 条交接指令，接着执行 ARM64 实验内核。没有运行完整 EFI。

首次试跑发现，发出启动请求后立刻查电源状态，仍可能读到之前的关闭状态。因此监控程序必须等到核心 7 已发出到达信号，再复查下线。只有[第 4 条进度](ram-heartbeat.md)已公布、有效日志长度达到 64 字节、退出标记正确且两次查到关闭，才报告成功。核心 7 在进入中断控制器初始化时主动下线。调试器仅在核心 0 做出判断后停住并复核共享内存。

| 测试 | 预期和实测 |
| --- | --- |
| 直接链接与合并链接，各用 2047 和 6335 MiB 可用内存 | 4 组均完成页表切换、内存和设备树检查。核心 7 关闭，中断阶段和计数均为零 |
| 核心 7 上线后停在交接前 | 核心 0 看到上线，未收到到达信号，进度为 0，一秒超时 |
| 核心 7 执行 EFI 交接后停在等待循环 | 核心 0 收到到达信号，进度仍为 0，一秒超时 |

故障测试通过选择等待程序的入口来模拟卡住。超时后电脑终止模拟器，未验证手机强制复位或自动返回安卓。现有 UMI 地址版和单核虚拟中断版重新构建后，四份实验内核均与改动前逐字节一致。真机还需要验证固件内存预留、跨核心缓存可见性、内核退出后的 USB 回传和超时恢复。

## 本地复查

沿用[内核链接](ram-platform.md)、[随机数服务](ram-rng.md)和[交接测试](ram-heartbeat.md)的本地输入。另需 llvm-objcopy。使用单独的目录，不要与 --virt-irq 或真机配置混用。

```sh
cd "$LAB"
D=$(mktemp -d "$LAB/paired.XXXXXXXX")
python3 "$REPO/tools/build_umi_platform.py" "$LAB/release" "$ALIOTH" "$D/obj" --paired
python3 "$REPO/tools/link_umi_core.py" mm-final/input.list "$TOUCH" "$RUNTIME" "$D/report" \
    --touch --ram-platform "$D/obj" --ld "$LD64" --nm "$NM" --baseline "$BASELINE" \
    --common-crypto "$COMMON/crypto"
```

完整扩展接口检查仍缺 67 项，链接工具返回 3。确认两种独立链接均成功后再运行以下测试。

```sh
cd "$REPO"
python3 tools/probe_paired.py "$D/report/standalone" --nm "$NM" \
    --loader out/umi26-xnu-probe/loader.efi
python3 -m unittest discover -s tests
```

此版仅供模拟，未测试手机中断、系统卷、Apple 账户或 App。没有添加或替代 Image4、AMFI 服务。仓库不包含加载器二进制、内核文件或实机日志。
