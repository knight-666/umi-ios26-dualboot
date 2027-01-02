# 小米 10 · Android 与 iOS 26.6.2 双启动研究

目标机型为 **小米 10 标准版（umi，骁龙 865）**。希望保留 Android 的启动和恢复能力，在同一台手机上验证 iOS 26.6.2（23G90）的硬件适配。

> **早期开发，暂无可刷镜像。** 小米 10 标准版已验证中文菜单、按键切换、超时返回安卓，以及实验 XNU 的早期启动和连续 600 轮定时唤醒。尚未加载苹果系统卷。请勿刷入。

阅读[逐文件移植方案与源码依据](docs/porting.md)，或查看[离线检查工具](tools/audit.py)和[边界测试](tests/test_audit.py)。

## 现在有什么

| 内容 | 当前进度 |
| --- | --- |
| [M18 两个工作线程交替唤醒](docs/umi-m18.md) | 八核虚拟机运行 301.042 秒，600 轮共 1,200 次任务全部通过。小米 10 版已完成电脑检查，真机待测。 |
| [首个用户程序读取](docs/umi-init-read.md) | 虚拟机中 XNU 读完 50,096 字节的自编 ARM64 程序，核对 13 个代码页摘要。尚未进入用户态。 |
| [BSD 组件与根目录挂载](docs/umi-bsd-root.md) | 虚拟机里 XNU 挂上只读测试卷，按路径交替读取两个文件，9,096 字节全部正确。两种坏盘都未挂载。还未进入完整 BSD 初始化。 |
| [三级 APFS 文件树](docs/umi-apfs-tree.md) | QEMU 中的 XNU 走完 155 个树节点，分 500 批读完 2,000 个文件，核对 900 万字节，回收 2,000 个文件节点。 |
| [正常 BSD 启动观察](docs/umi-bsd-boot.md) | 四次独立虚拟机启动都在进入 BSD 前报告缺少 Image4 接口。AMFI 也未注册。 |
| [测试签名与 TrustCache v4 查询](docs/umi-signed-query.md) | 虚拟机用固定样本测试 13 个接口，XNU 加载入口拒绝 4 种不允许的类型。只验证了实验签名，Image4 和 AMFI 仍未注册。 |
| [内存接口与 TrustCache 版本](docs/umi-heap-trust.md) | 权限解析文件重编译后不再缺两个内存符号。XNU 在虚拟机完成 56 次分配和释放。旧 TrustCache 仍不兼容。 |
| [安全组件架构与注册入口](docs/umi-registration-abi.md) | 新版 XNU 的三个接收入口通过 18 组隔离测试。正常启动仍缺少提供验签服务的组件。 |
| [预链接扩展清单](docs/umi-prelink-catalogue.md) | 12 次虚拟机启动验证了扩展清单读取、条目登记和早期安全扫描。测试条目没有可执行代码。 |
| [信任服务依赖](docs/umi-trust-readiness.md) | 旧版参考内核的 AMFI 能单独注册，接口布局不同。目标内核仍缺 Image4 和 AMFI 提供方。 |
| [APFS 只读测试](docs/umi-apfs-probe.md) | QEMU 中的 XNU 用私有挂载点分别从两张合成盘读出 5,000 字节。更换目录名和文件位置后也能读对。尚未挂载 iOS 系统卷。 |
| [VFS 与 FAT12 路径读取](docs/umi-volume-probe.md) | 虚拟机中的 XNU 通过挂载、目录查找、读取和卸载接口，读出跨越两个不连续数据块的文件。两种坏盘均被拒绝。 |
| [XNU 块设备注册与读回](docs/umi-block-probe.md) | 虚拟机按设备号分发 144 个请求，136 次读取正确、8 次错误请求被拒绝。全部读完和提前关闭都能注销设备。尚未挂载文件系统。 |
| [存储与只读测试盘](docs/umi-storage-roadmap.md) | 虚拟机中的 XNU 工作线程核对 136 种读取范围、拒绝 17 种错误请求，能定位两种人为故障。使用 64 KiB 自制数据盘。 |
| [M17 连续 600 轮定时唤醒](docs/umi-m17.md) | 小米 10 真机返回 M17-00-6-600，60.617 秒内完成 600 轮定时唤醒。核心 7 已下线，内存已回收，手机自动返回安卓。5 分钟长测仅在虚拟机上通过。 |
| [M16 线程调度与延时唤醒](docs/umi-m16.md) | 小米 10 真机返回 M16-00-6-1。核心 7 上的 XNU 工作线程执行一次，成功唤醒启动线程。核心 7 已下线，2 GiB 内存已回收，手机自动返回安卓 |
| [M15 连续五次中断与心跳](docs/umi-m15.md) | 小米 10 真机返回 M15-00-5-5。实验 XNU 连续处理五次定时器中断，核心 0 逐次确认。核心 7 已下线，内存已回收，手机自动返回安卓 |
| [M14 单次定时器中断](docs/umi-m14.md) | 小米 10 真机返回 M14-00-5-1。实验 XNU 完成一次 27 号定时器中断处理，核心 7 下线，内存已回收，手机自动返回安卓。尚未启动调度器 |
| [M13 读取中断控制器和计数器](docs/umi-m13.md) | 小米 10 真机返回 M13-00-4-1F。核心 7 的中断接口通过只读检查，计数器在走，虚拟定时器仍关闭。已回收内存并自动返回安卓，尚未验证定时器中断送达 |
| [M12 实验 XNU 早期启动](docs/umi-m12.md) | 小米 10 真机返回 M12-00-4。实验 XNU 自行切换页表，通过内存与设备树检查，在设置中断控制器前退出。已确认下线、内存回收和自动返回安卓。未启动完整 iOS |
| [M11 高地址和启动交接](docs/umi-handoff.md) | 小米 10 真机返回 M11-00-5。核心 7 在高地址读取合成启动参数与设备树，开启缓存后完成五次心跳，触发预期异常并退出。已自动回到安卓，未启动 XNU |
| [M10 核心 7 开启 MMU](docs/umi-mmu.md) | 小米 10 真机返回 M10-00-5。核心 7 使用 16 KiB 页表从虚拟地址运行，五次心跳、退出、下线和页面回收均通过。已自动回到安卓，未启动 XNU |
| [M9 独立 ARM64 程序](docs/umi-heartbeat.md) | 小米 10 真机返回 M9-00-5。核心 7 从指定内存页执行程序，核心 0 确认五次心跳、下线和页面释放。未启动 XNU |
| [M8 跨核心内存交换](docs/umi-exchange.md) | 小米 10 真机返回 M8-00-3。核心 0 和 7 在 2 GiB 预留区的三处完成双向数据交换，核心 7 下线，内存已释放。M8 未启动 XNU |
| [M7 内存预留测试](docs/umi-memory.md) | 小米 10 真机返回 M7-0。已申请、核对并释放预定的 2 GiB 内存，随后自动返回安卓。未启动 XNU |
| [核心 0 监控 XNU 启动](docs/ram-paired.md) | QEMU 中核心 7 完成内核页表切换。电脑可通过虚拟串口区分正常下线和 3 种超时，支持保存本轮结果。真机结果见 [M12](docs/umi-m12.md) |
| [小米 10 板级配置](devices/umi/) | 已通过 HakiOS 上游的设备配置检查，已生成包含 umi 的配置表。仅声明基础平台信息，未启用外设特性，未指定存储写入区域 |
| [中文启动菜单](docs/loader.md) | 第四版真机读到核心 0、EL1、支持 16 KiB 分页和 6336 MiB 连续内存段。已确认回到安卓 |
| [核心 7 独立启动](docs/core7.md) | 第五版真机状态码 100。核心 0 监控，核心 7 在 EL1 回报、支持 16 KiB 分页并下线，随后回到安卓。未在手机上运行 XNU |
| [指针认证检测](docs/umi-features.md) | 核心 0 和 7 的 ISAR1 均未报告地址认证或通用认证。安卓 8 条记录均未列出 paca 或 pacg。当前没有证据确认 arm64e 可用 |
| [USB 诊断回传](docs/umi-usb-report.md) | U6 真机临时启动一次。电脑自动读到状态码 100，确认同一台小米 10 自动回到安卓并完成启动。未启动 XNU |
| [Image4 和 AMFI](docs/ram-trust.md) | [四版接口对照](docs/ram-trust-abi.md)发现布局差异。8 组模拟启动已核对[64 字节运行时预留区](docs/ram-trust-storage.md)，其中 4 组 virt 测试到达信任缓存初始化入口。两项服务都未注册，尚未执行签名验证 |
| [内核随机数服务](docs/ram-rng.md) | 4 组 QEMU virt 测试完成注册和内存管理的首次随机数请求，心跳任务已排队。未在手机测试 |
| [中断与定时器](docs/ram-irq.md) | 单独的 QEMU virt 测试版在 4 组启动中处理 12 次虚拟定时器中断，进入 kernel_bootstrap。手机硬件中断未验证 |
| [页表切换和心跳](docs/ram-heartbeat.md) | 小米 10 地址配置的 4 组 QEMU 测试通过。XNU 已切换到正式内核页表并完成内存初始化。停在中断控制器初始化入口。10 秒心跳仅用模拟时钟测过 |
| [内核本体离线链接](docs/ram-platform.md) | 直接缺失接口从 3 项降至 0 项。已链接两个不加载外部扩展的 ARM64 实验文件。完整扩展接口仍缺 67 项 |
| [ARM64 内核组件](docs/xnu-probe.md) | 两套主板接口分别用两种方式编译，各通过同一批 57 组 ARM64 模拟检查 |
| [HakiOS common 对照](docs/common26.md) | 修正外设窗口以覆盖主时钟控制器。1,007 个对象已部分链接，仍缺 70 个符号，没有可启动内核 |
| [小米 10 实体键移植](docs/umi-buttons.md) | 复用 K40 的 PM8150 按键驱动，接入 BSD 启动代码。7 组电脑模拟测试通过，1,008 个对象部分链接，仍缺 70 个符号。尚未实机运行 |
| [小米 10 触屏移植](docs/umi-touch.md) | 接入旧版小米 10 的 ST 触控、升压和供电代码。6 组触控模拟检查通过，1,011 个对象部分链接，仍缺 70 个符号。未验证真机芯片标识及供电 |
| [UMI 内核构建](docs/xnu-native.md) | 启动入口和主板检查已编译。常规构建仍缺 5 项内存管理与保护组件 |
| [DriverKit 和链接复查](docs/driverkit.md) | Xcode 生成 19 组接口，全部 129 个 C++ 目标文件已重编。诊断链接从 315 个未解析符号降到 203 个 |
| [内存映射实验](docs/pmap.md) | 离线编译了实验性 pmap.o，试链接剩 70 个符号。56 组 ARM64 模拟检查通过。平台接口未经硬件验证，不能启动 |
| [设备内存访问](docs/umi-dma.md) | 已在安卓真机只读核对两套 SMMU 驱动和 5 个客户端分组。设备编号分类通过 208 项 ARM64 离线测试，尚未接入内核。UFS 的分组未知 |
| 双系统 | 标准版上游报告在一台 MIUI 手机上验证了 Android 与 iOS 16.5 的启动菜单。本项目尚未验证 26.6.2 |
| 硬件与应用 | 目前的显示和按键验证限于启动菜单。iOS 显示、触控、电池、Wi-Fi 和系统应用均待验证。未验证 Apple ID 或 App Store |

## 先做什么

1. 保留小米 10 的 Android 入口和恢复路径。先解决[平台接口与内存布局缺口](docs/pmap.md)，再核对入口地址、中断和时钟。
2. 在临时启动环境中验证新内核能识别 `umi`、显示画面并重启回 Android。第一阶段不给 iOS 分配存储写入权限。
3. 分别接入触控、按键、电量与温度、GPU 和 Wi-Fi。能看见桌面、能操作、能长时间运行各自需要测试。
4. 最后才考虑常驻菜单。现有工程的系统卷、启动记录和数据区位置相互冲突，必须先完成离线检查和恢复测试。

## 在电脑上复现两项检查

使用 Python 3.10 或更新版本，在本仓库根目录执行。无需手机或额外的 Python 包。

```sh
python -m unittest discover -s tests -v
python tools/audit.py size 4629692416
```

第二行使用至尊版作者记录的系统卷字节数。结果会显示该大小超过单次 USB 传输上限 334,725,121 字节，同时落在旧菜单接受的大小区间内。两项检查独立，均不能证明系统可以启动。要比较源码，请看[四个参考版本和复核方法](docs/porting.md)。

## 只读检查安卓手机

手机在 Android 中正常开机、已授权这台电脑使用 ADB 时，可以在电脑上执行以下命令。

```sh
python tools/probe_android.py
```

如果 ADB 不在搜索路径中，用 `--adb` 指定 Android SDK 中的 adb 路径。脚本只查询一台 USB 手机的机型、系统版本、屏幕尺寸、启动状态和几个分区链接。它不会请求 root、重启、读取用户文件或刷写分区。输出只显示在本地，请先检查内容再决定是否分享。

注意 [umi 旧版存储工具的机型假设](https://github.com/EndermanV/hackios-xnu-kernel-umi/blob/eeb043a4fc41fd995aa87db2543250cc0dbde613/tools/darwin-write.py#L16-L24)。如果 `reference_conflicts` 包含 `reference_darwin_node_is_android_userdata`，说明参考工程里的存储编号在当前手机上指向安卓用户数据。即使冲突列表为空，也没有检查原始分区表、启动镜像和恢复能力，不能据此决定刷机。

## 在电脑上检查板级配置

这里的 `board.dts` 和 `soc.dtsi` 采用 HakiOS 的设备描述格式，不能当作 Android 设备树刷入手机。使用上游 [darwin 分支的指定提交](https://github.com/oosexgang/hakios-xnu-kernel/tree/f52ccab49d3ac6e22d2eed7f984e6f76984ef154)，在本仓库根目录运行下列命令。假设上游目录为同级的 `hakios-xnu-kernel`。

```sh
python -X utf8 ../hakios-xnu-kernel/tools/boards.py --devices devices check
python -X utf8 ../hakios-xnu-kernel/tools/boards.py --devices devices gen --out out/boards
```

检查 `out/boards/platforms.h` 中是否出现 `platform_umi`。这一步不需要手机或系统镜像。板级参数以[小米 10 启动器的 platform_umi](https://github.com/EndermanV/hackios-xnu-kernel-umi/blob/eeb043a4fc41fd995aa87db2543250cc0dbde613/devices/xiaomi-mi-10/loader/loader.c#L598-L605)为起点，外设地址范围已根据[主时钟控制器位置](docs/common26.md)调整。

## 一起参与

欢迎通过 [Issues](https://github.com/knight-666/umi-ios26-dualboot/issues) 提交可复现的问题，或按[贡献指南](CONTRIBUTING.md)发起 Pull Request。优先欢迎能在电脑上复现的测试与不涉及个人信息的机型差异报告。

本项目由社区独立研究，与 Apple、小米及各参考仓库无隶属关系。提交前请阅读[来源、许可与公开范围](NOTICE.md)。仓库没有为全部代码统一授权，也不提供 iOS、Apple SDK、手机固件或可刷写的系统包。
