# 小米 10 的临时启动菜单

**本地测试包只用于研究开机菜单。** 它包含 ARM64 启动器、小米 10 的 UEFI 和设备树，没有 iOS 内核、系统卷或常驻安装程序。下列命令只读本机已有的源文件和构建输入，不连接手机。请勿将输出写入手机。

## 首次真机测试与第二版改动

[第一版代码](https://github.com/knight-666/umi-ios26-dualboot/commit/e6b1e8d774b1de16588ca51c574692a5505d4381)在一台标准版 umi 上通过 Fastboot 临时加载了一次。主机收到了发送和启动成功的回执，现场观察到 HakiOS 界面。约 135 秒时再次检测到 Android 的 ADB 接口，约 144 秒时读到 `sys.boot_completed=1`。没有执行刷写或分区操作。

本次没有确认菜单文字、按键响应和倒计时，也没有采集固件内部的执行记录。回到安卓的时间与预期接近，仍不能确定是哪条路径触发了重启。看到启动标志不能证明 EFI 菜单已经运行。

第一版通过固件文字控制台输出。第二版 [RAM TEST 02](../loader/umi26_draw.h) 直接使用已检查的屏幕缓冲区，显示版本、选中项和剩余秒数。电脑测试模拟两种像素顺序、每行额外填充、倒计时和按键，核对写入范围。第二版还没有上机。下次验证需分别记录版本标识是否出现、秒数是否变化和安卓最终是否正常开机。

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
python3 tools/build_loader.py --umi ../umi --darwin ../darwin \
  --xnu-boot ../xnu-12377.121.6/pexpert/pexpert/arm64/boot.h
```

[构建程序](../tools/build_loader.py)核对输入文件的 SHA-256，随后只在临时副本上应用[补丁](../loader/umi26.patch)。不要直接修改原来的 16.5 工程。两个测试分别检查以下内容。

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
  --check-menu out/umi26-ram/menu.payload
```

输出在 `out/umi26-ram/`。打包时核对 U 的打包脚本与引导代码、Mu 的打包脚本和 ramdisk、设备树和编译出的 208 字节引导代码。工具链版本差异可能触发拒绝，需先复核输入。UEFI 是本地构建，工具检查其 3 MiB 长度并打印摘要，不鉴定固件来源或设备兼容性。

第二步拆开 Android v1 格式的包，检查分段、解压结果、设备树及内嵌数据。第三步把实际的菜单数据交给 C 解析器。测试成功只说明电脑上的生成和读取过程一致。恢复测试、真机显示、系统卷存储和完整双启动仍未通过。
