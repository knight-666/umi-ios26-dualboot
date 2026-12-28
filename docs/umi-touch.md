# 小米 10 触屏适配

在电脑上将旧版小米 10 触控、升压和电源控制代码编译成了三个 ARM64 目标文件。它们与[按键实验](umi-buttons.md)的 1,008 个对象完成部分链接。测试覆盖触控事件和控制器的模拟响应。手机仍在安卓上，尚未运行这份驱动。

## 为什么选小米 10 的驱动

安卓输入服务报告设备名 fts，横坐标 0 至 1079，纵坐标 0 至 2339，物理屏幕分辨率 1080 × 2340。范围与[原机型的 ST FTS521 源码](https://github.com/JopangJovan/hackios-xnu-kernel-umi/blob/30cc789da2fab3bce00bdcc8b9d016ae9df4f9d7/devices/xiaomi-mi-10/overlays/xnu/files/bsd/dev/umi_touch.c)吻合。该驱动用 I²C，预期芯片标识为 0x3639。[K40 的 FocalTech FT3658U 驱动](https://github.com/xiongnemo/hakios-alioth27/blob/7a72a4809f6b7bd17fe20ea57b1332deb6298a97/drivers/board/fts.c)用 SPI，预期标识为 0x5652。本次只读了安卓提供的设备信息，没有从控制器读取芯片标识。屏幕尺寸和名称无法单独确认芯片型号。

## 接入方式

- [构建工具](../tools/umi_touch.py)验证三个源文件的版本，只在临时目录适配头文件、主板属性和日志。新旧两处机型检查统一使用 /chosen 下的 darwin-board。去掉了原始触点数据的打印。
- [启动代码](../kernel/umi26_touch.c)要求主板匹配并由旧驱动检查专用参数。默认关闭，开启按键或设置通用触屏参数都不会启动这份驱动。驱动入口位于 BSD 启动阶段，早期内核失败时无法到达。
- [升压控制](https://github.com/JopangJovan/hackios-xnu-kernel-umi/blob/30cc789da2fab3bce00bdcc8b9d016ae9df4f9d7/devices/xiaomi-mi-10/overlays/xnu/files/bsd/dev/umi_touch_boost.c)使用按键模块的 SPMI 总线锁。[电源控制](https://github.com/JopangJovan/hackios-xnu-kernel-umi/blob/30cc789da2fab3bce00bdcc8b9d016ae9df4f9d7/devices/xiaomi-mi-10/overlays/xnu/files/bsd/dev/umi_rpmh.c)只保留触屏所需的 LDO 供电路径。当前 RPMh 锁仅用于这个客户端，增加其他客户端前需统一仲裁。
- 按键和触屏各有独立的[内核队列](../kernel/umi26_input_queue.h)。触屏记录包括时间、触点编号、动作和归一化坐标。控制器复位前先释放所有触点，以免丢失抬手事件。队列还没有接到图形界面。
- 实际驱动启动会操作 GPIO 和供电寄存器，芯片标识检查发生在供电之后。模拟测试没有执行这些硬件操作，不能据此确认供电配置安全或真机可用。

## 电脑测试

[测试程序](../tests/umi_touch.c)使用与 ARM64 构建相同的事件解码、复位、初始化和启动判断代码。在电脑上模拟通信、时间和引脚。供电和底层总线驱动只做了编译和链接检查。

| 检查 | 结果 |
| --- | --- |
| 机型、参数、重复启动 | 仅匹配时派发一次模拟线程 |
| 两个对角、移动、重复事件 | 归一化坐标正确，相同事件不重复上报 |
| 十个触点、越界、逆序松开 | 忽略无效数据，每个触点独立释放 |
| 复位超时 | 释放两个活动触点，等待次数有上限 |
| 错误芯片、通信错误、正确应答 | 拒绝错误标识，传输失败时停止，模拟正确标识时完成初始化 |
| 40 个连续事件写入 32 条的队列 | 丢失数为 8，仍可接收下一次抬手 |

七组按键测试也通过。两种最终链接均失败，仍有 3 个直接调用和 67 个只由导出要求引入的缺失符号。后者含 19 个 IOUnifiedAddressTranslator、19 个 Gen3DART、14 个 pmap IOMMU 和 15 个其他接口。保留原始导出集合，详见[直接调用分析](umi-dma.md)。本实验沿用既有混合构建环境，尚未生成可启动的 iOS 26.6.2 内核。

## 本地复查

沿用[按键实验的环境](umi-buttons.md)。UMI 指向 JopangJovan/hackios-xnu-kernel-umi 的本地源码，固定提交为 `30cc789da2fab3bce00bdcc8b9d016ae9df4f9d7`。BASELINE 采用按键构建的 direct.log。

```sh
cd "$LAB"
D=$(mktemp -d "$LAB/touch.XXXXXXXX")
python3 "$REPO/tools/build_umi_buttons.py" "$ALIOTH" "$LAB/release" "$D/obj" --umi-touch "$UMI"
python3 "$REPO/tools/link_umi_core.py" mm-final/input.list "$D/obj" "$RUNTIME" "$D/check" \
    --touch --ld "$LD64" --nm "$NM" --baseline "$BASELINE"
```

链接工具核对启动引用、触控供电调用、总线锁和队列定义。当前返回值 3 表示两次最终链接均失败，缺失符号与基线一致。所有外部源码、生成的头文件、目标文件和原始日志只留在本地。
