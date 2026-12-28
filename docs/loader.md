# 小米 10 的临时启动菜单

**本地测试包只用于研究开机菜单。** 它包含 ARM64 启动器、小米 10 的 UEFI 和设备树，没有 iOS 内核、系统卷或常驻安装程序。下列命令只读本机已有的源文件和构建输入，不连接手机。请勿将输出写入手机。

## 真机记录

[第五版的核心 7 诊断](core7.md)已在真机上收到应答并确认下线。该版单独构建，默认第四版不会唤醒其他核心。

[第一版代码](https://github.com/knight-666/umi-ios26-dualboot/commit/e6b1e8d774b1de16588ca51c574692a5505d4381)在一台标准版 umi 上通过 Fastboot 临时加载了一次。主机收到了发送和启动成功的回执，现场观察到 HakiOS 界面。约 135 秒时再次检测到 Android 的 ADB 接口，约 144 秒时读到 `sys.boot_completed=1`。没有执行刷写或分区操作。

本次没有确认菜单文字、按键响应和倒计时，也没有采集固件内部的执行记录。回到安卓的时间与预期接近，仍不能确定是哪条路径触发了重启。看到启动标志不能证明 EFI 菜单已经运行。

第一版通过固件文字控制台输出。第二版 [RAM TEST 02](../loader/umi26_draw.h) 直接使用已检查的屏幕缓冲区，显示版本、选中项和剩余秒数。电脑测试模拟两种像素顺序、每行额外填充、倒计时和按键，核对写入范围。

[第二版代码](https://github.com/knight-666/umi-ios26-dualboot/commit/8d3a5f05b98a03d4c5a3e37c4922f4bf498ae2bc)在同一台 umi 上临时加载一次。现场确认菜单和倒计时可见，音量下键能切换选中项。未按电源键，倒计时结束后手机自行重启。主机约第 99 秒重新看到 ADB，约第 110 秒读到 `sys.boot_completed=1`，机型和安卓版本与启动前一致。未刷写分区。

这次验证了菜单超时后能回到安卓。主机计时与菜单设定的 90 秒加 8 秒及安卓开机耗时不能完全对上，尚未校准固件计时。

第三版“启动测试 03”使用简体中文。现场确认中文显示清晰，按电源键后能看到返回提示，随后手机回到安卓。菜单中的 iOS 26 标为“未安装”。本机未安装常驻菜单，未启动 iOS。

中文标签在编译前排好版，启动时无需安卓字体。仓库中的 [标签数据](../loader/umi26_labels.h)由 [生成脚本](../tools/make_labels.py)使用 Noto Sans SC 可变字体渲染。普通编译无需 Pillow 或字体文件。修改文案时可用安装了 Pillow 的 Python 运行 `python tools/make_labels.py /path/to/NotoSansSC-VF.ttf`，随后重跑 C 测试和打包。标签只包含菜单文字的灰度图，不包含字体文件。

## 第四版的硬件读数

小米 10 标准版已临时启动第四版一次。现场读到启动核心 0、运行级别 EL1、支持 16 KiB 分页、连续内存 6336 MiB。Fastboot 确认临时启动后，电脑约在第 122 秒重新识别到安卓调试设备，第 131 秒读到安卓开机完成。时间包含重启和安卓启动，不代表菜单倒计时长度。没有刷写分区或加载 XNU。

[原机型启动器](https://github.com/EndermanV/hackios-xnu-kernel-umi/blob/eeb043a4fc41fd995aa87db2543250cc0dbde613/devices/xiaomi-mi-10/loader/loader.c#L3346-L3351)要求受监控的内核运行在另一颗核心。继续使用核心 0 监控、核心 7 运行内核的测试方案。核心 7 尚未在本次真机测试中启动，仍需单独验证其运行级别、分页能力和回退路径。

[模拟输入](../tests/xnu26/fixture.c)只复用了内存段长度，基址仍为模拟值。扣除 1 MiB 日志区后向内核传递 6335 MiB，内核自身和其他保留区还要占用空间。该数字不能用于推算实际可分配内存或系统卷大小。

“启动测试 04”在菜单打开前读取一次[启动环境](../loader/umi26_observe.h)，只在屏幕上显示。保留第三版倒计时和按键行为。两版的启动引导代码、UEFI、设备树和初始内存盘逐字节一致。第四版已完成电脑端打包、菜单解析和模拟显示测试。

| 屏幕项目 | 含义与局限 |
| --- | --- |
| 启动核心 | 按小米 10 设备树中的核心编号规则解释 MPIDR。未知编号显示“未知”。当前核心与计划运行内核的物理核心 7 可能不同 |
| 运行级别 | CurrentEL 的级别值，仅代表菜单运行时的状态。不能由它推断内核交接后有哪些平台保护 |
| 16K 分页 | 根据 [ID_AA64MMFR0_EL1 的 TGRAN16 字段](https://github.com/torvalds/linux/blob/v6.12/arch/arm64/tools/sysreg)判断当前核心是否报告支持 16 KiB 页。0 为不支持，1 或 2 为支持，其他编码显示未知。没有切换页表 |
| 连续内存 | 从一次 UEFI 内存图中选取常规内存，避开屏幕和加载区，对齐至 32 MiB，单段上限 7936 MiB。读取失败显示“未知”。没有合并内存段、申请页面或确认真实可分配量。此数值包含尚未减去的日志及启动保留空间 |

该版没有尝试处理器切换或 XNU 启动。即使四项看起来正常，也需要另行验证目标核心、页表交接和驱动保护。异常情况应先记录画面，不要据此选择刷写位置。

## 菜单设计

[打包工具](../tools/pack_menu.py)生成的 XNUP 数据只包含 `loader.efi` 和 `umi-ram-menu`。启动器按这个组合直接打开临时菜单，无需等待电脑发送 USB 命令。诊断包不启动加载器的 USB 命令通道。没有菜单标记时，入口会拒绝继续。它不会去磁盘搜索另一个系统。

| 操作 | 预期行为 |
| --- | --- |
| 打开菜单 | 默认选中 Android，iOS 行标为不可用 |
| 按下并松开音量下键 | 改变选中项。开机时一直按住的按键需要先松开 |
| 按电源键确认 Android | 等待 8 秒后请求重启 |
| 确认 iOS | 提示没有内核，跳过内核调用，等待 8 秒后请求重启 |
| 菜单打开后 90 秒没有确认 | 即使选中 iOS，也选择 Android，等待 8 秒后请求重启 |

这里的 Android 入口依赖原来的启动分区完好。电脑端测试只模拟按键与计时器，验证到请求重启的位置。实际时长还取决于固件和硬件计时器。

## 电脑端测试

在 Linux 或 WSL 中运行。准备 Python 3.10 以上、Clang 和 GNU patch。两个源码目录使用[参考版本表](porting.md)的 [U](https://github.com/EndermanV/hackios-xnu-kernel-umi/tree/eeb043a4fc41fd995aa87db2543250cc0dbde613) 与 [D](https://github.com/oosexgang/hakios-xnu-kernel/tree/f52ccab49d3ac6e22d2eed7f984e6f76984ef154)。示例假设源码与本仓库同级。可选的 `--xnu-boot` 指向 [Apple 公开的 ARM64 boot.h](https://github.com/apple-oss-distributions/xnu/blob/xnu-12377.121.6/pexpert/pexpert/arm64/boot.h)，使用未经修改的指定版本。

```sh
python3 -m unittest discover -s tests -v
python3 tools/check_board.py --umi ../umi --darwin ../darwin
python3 tools/build_loader.py --umi ../umi --darwin ../darwin \
  --xnu-boot ../xnu-12377.121.6/pexpert/pexpert/arm64/boot.h
```

[构建程序](../tools/build_loader.py)核对输入文件的 SHA-256，随后只在临时副本上应用[补丁](../loader/umi26.patch)。不要直接修改原来的 16.5 工程。

- [主板识别测试](../tests/umi26_board.c)将 U 的真实平台参数与 D 根据本仓库设备描述生成的参数进行比较。它用 U 的设备树写入代码生成 `/chosen` 节点，交给 D 的内置主板查找代码，验证选中 `umi` 和 `sm8250`，并检查未声明存储写入区。测试模拟设备树读取接口并关闭其他主板来源。节点截断、缺少新属性、缺少字符串结束符、尾部多余数据、其他机型和节点名错误共六种输入均未匹配。测试不运行完整内核。

- [ARM64 编译检查](../tests/umi26_xnu.c)逐项比较 Apple 头文件与启动器的字段宽度、位置和结构总大小，包含显示信息。命令行从 608 字节变为 1024 字节，整个参数结构为 1152 字节。`bootFlags` 和 `memSizeActual` 分别从偏移 1136 和 1144 开始。该检查覆盖公开头文件，不能证明最终编译的内核与它完全一致。
- [电脑端 C 测试](../tests/umi26_host.c)使用打过补丁的解析器、设备树写入代码和菜单状态逻辑。它对照 D 的结构，检查两种主板属性都写入 `umi`，模拟按键、计时和损坏的数据。它不会执行固件、访问硬件寄存器或跳入内核。

[启动参数检查](../loader/umi26.h)还限制了 1080 × 2340 的帧缓冲范围，允许每行带填充，为日志预留末尾 1 MiB。未来单独的 USB 研究路径需要明确声明 `umi:1024` 布局，并通过单核参数和菜单选择检查。该声明只能帮助发现误配。诊断包没有启用该路径。

## 可选的本地编译与打包

还需要 lld-link、设备树工具 dtc 与 fdtget、aarch64-linux-gnu-objcopy，以及本地已经为 **umi** 准备的构建目录。下例中 `HEADERS` 含 `identity.h`、`owner_key.h` 和 `darwin_identity.h`。`MU` 含本地构建的 `Build/umiPkg/RELEASE_CLANGPDB/FV/SILICIUM_UEFI.fd`、`Resources/DTBs/umi.dtb`、`Resources/ramdisk` 与 `Resources/Scripts/mkbootimg.py`。不要上传这些输入或输出。

```sh
HEADERS=../umi/out/xiaomi-mi-10
MU="$HEADERS/Mu-Silicium"
python3 tools/build_loader.py --umi ../umi --darwin ../darwin --headers "$HEADERS"
python3 tools/pack_menu.py --umi ../umi --mu "$MU"
python3 tools/build_loader.py --umi ../umi --darwin ../darwin \
  --check-menu out/umi26-ram-04/menu.payload
```

第四版输出在 `out/umi26-ram-04/`，保留第三版目录。打包时核对 U 的打包脚本与引导代码、Mu 的打包脚本和 ramdisk、设备树和编译出的 208 字节引导代码。工具链版本差异可能触发拒绝，需先复核输入。UEFI 是本地构建，工具检查其 3 MiB 长度并打印摘要，不鉴定固件来源或设备兼容性。

第二步拆开 Android v1 格式的包，检查分段、解压结果、设备树及内嵌数据。第三步把实际的菜单数据交给 C 解析器。测试成功只说明电脑上的生成和读取过程一致。恢复测试、真机显示、系统卷存储和完整双启动仍未通过。
