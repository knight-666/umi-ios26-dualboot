# 小米 10 实体键移植

红米 K40 的[按键驱动](https://github.com/xiongnemo/hakios-alioth27/blob/7a72a4809f6b7bd17fe20ea57b1332deb6298a97/drivers/board/buttons.c)已在电脑上接入小米 10 的 XNU 12377.121.6 实验构建。BSD 启动代码引用了按键入口，模拟的按键事件能到达内核队列。还没有在手机上运行这份内核，也没有连接图形界面。

## 为什么可以借用这份驱动

[K40 的设备描述](https://github.com/xiongnemo/hakios-alioth27/blob/7a72a4809f6b7bd17fe20ea57b1332deb6298a97/arch/arm64/boot/dts/alioth/board.dts#L49-L57)注明了小米 10 旧驱动的出处。对照[旧版 umi_keys.c](https://github.com/JopangJovan/hackios-xnu-kernel-umi/blob/30cc789da2fab3bce00bdcc8b9d016ae9df4f9d7/devices/xiaomi-mi-10/overlays/xnu/files/bsd/dev/umi_keys.c)，三颗按键都接在 PM8150 上。

| 按键 | 外设编号 | 按下时的状态 |
| --- | --- | --- |
| 电源 | 0x008 | 第 0 位为 1 |
| 音量下 | 0x008 | 第 1 位为 1 |
| 音量上 | 0x0c5 | GPIO6 第 0 位为 0 |

三份小米 10 硬件表的 SPMI 控制器、配置和读取窗口地址均为 0x0c440000、0x0c40a000 和 0x0e600000。安卓实机列出了 qpnp_pon 和 gpio-keys。具体通道仍由驱动运行时查找。音量上只在引脚已开启、设为输入且上拉时工作。

## 做了哪些改动

- [构建工具](../tools/build_umi_buttons.py)在临时目录生成仅含 umi 的板表，唯一功能是 buttons-pmic。默认主板配置、手机分区和外部源码树保持原样。没有配置 PMIC 写通道。
- [适配层](../kernel/umi26_buttons.c)改用内核日志和独立的 32 条事件队列。每条事件有时间、键号和按下或松开状态。队列满时丢弃最早记录并累计丢失数。没有引入 K40 的屏幕、触摸、调频或输入设备节点。
- 单独构建的 bsd_init.o 在启动第一个用户进程前调用 umi26_buttons_start。仅在设备名匹配、板表启用按键且明确指定 `buttons=1` 时才调用驱动。到达此处需要先完成早期内核初始化和根文件系统挂载。
- [模拟测试](../tests/umi_buttons.c)用独立的地址和模拟外设运行同一份驱动代码。两种电源模块子类型、引脚关闭、驱动关闭、其他机型、只开触屏、无效参数共七组通过。测试检查按下、松开、长按不重复、错误状态位不触发以及 PMIC 写入次数为零。模拟器允许向读取窗口提交读请求。

## 本地复查

使用可信的 Linux 实验目录和 Clang 20。REPO 指向本仓库，LAB 指向已有的[本地 XNU 构建目录](xnu-native.md)，RUNTIME、LD64、NM 和 BASELINE 沿用[上一次链接检查](common26.md)。ALIOTH 是本地的 xiongnemo/hakios-alioth27 源码，固定提交为 `7a72a4809f6b7bd17fe20ea57b1332deb6298a97`。需要其 tools、drivers/board、include/board、workbench/fakekernel 和 workbench/spmi_model.h。

```sh
cd "$LAB"
D=$(mktemp -d "$LAB/buttons.XXXXXXXX")
python3 "$REPO/tools/build_umi_buttons.py" "$ALIOTH" "$LAB/release" "$D/obj"
python3 "$REPO/tools/link_umi_core.py" mm-final/input.list "$D/obj" "$RUNTIME" "$D/check" \
    --buttons --ld "$LD64" --nm "$NM" --baseline "$BASELINE"
```

只在本地生成四个 ARM64 目标文件。新编译目标为 arm64-apple-ios26.0，既有实验仍混有最低版本为 16.5 的对象和链接设置。上游 Clang 对 BSD 头文件的 Apple 专用警告组会报告一条警告。没有验证完整 iOS 26.6.2 系统的兼容性。

本轮合并 1,008 个对象。链接工具核对了 BSD 启动入口的引用、按键驱动和队列的定义。直接链接和合并后链接都缺相同的 70 个符号，其中 3 个有直接调用。工具返回 3 表示两次最终链接都失败且缺口与基线一致。生成的 MH_OBJECT 无法启动。

仓库只提供适配代码、测试和复查工具。外部源码、生成的板表、编译产物和手机日志均不随仓库发布。
