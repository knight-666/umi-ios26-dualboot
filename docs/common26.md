# 小米 10 与 HakiOS common 的对照

**仍不能启动 iOS 26。** 本次验证范围是主板参数、ARM64 组件和内核部分链接。没有运行其他手机的启动包，也没有向手机写入数据。

## 哪些结果可参考

以下设备进度来自各项目的作者。本项目未独立复现他们的系统启动结果。

| 项目 | 对这次适配有用的信息 |
| --- | --- |
| [UniXNU 小米 10](https://github.com/reAAAq/UniXNU-umi/blob/3eb72578597d2ca16471b172d45eddc096a34a04/README.md#L5-L10) | 同一机型报告进入 iPadOS 17.7.11 设置助手、触控可用，未确认桌面。 |
| [小米 10S](https://github.com/printlndarling/hakios-thyme/blob/a667e598565976b555c731b045f7ee063ac15221/README.md) | XNU 8796.121.2、iOS 16.5。硬件相关，内核版本不同。 |
| [小米 10 至尊版](https://github.com/ClEirayiya/MI10U-ios26/blob/d7ed7c3eb49ef293559cb31c5b78ede7ccd3a3a0f90537cc04be37140a5fc582/README.md) | 报告 iOS 26.6.2 的 SpringBoard 进程运行，画面仍不完整。包和硬件参数不能直接用于标准版。 |
| [HakiOS common](https://github.com/oosexgang/hakios-xnu-kernel/blob/af2c28996adea7dabcc63fe323a8170e1e8b9dd3/README.md#L13-L17) | 作者报告骁龙 780G 上进入 26.6.2 桌面。[上游清单](https://github.com/oosexgang/hakios-xnu-kernel/blob/af2c28996adea7dabcc63fe323a8170e1e8b9dd3/kernel/UPSTREAM)固定的 Apple XNU 12377.121.6 与本地研究版本一致。 |
| [红米 K40 alioth](https://github.com/xiongnemo/hakios-alioth27/blob/7a72a4809f6b7bd17fe20ea57b1332deb6298a97/arch/arm64/boot/dts/alioth/README.md#L1-L22) | 骁龙 870，作者报告从内存运行至 iOS 27.2 桌面。其板级描述给出了核对 SM8250 时钟控制器的线索。 |

### 三个直接引用

核对了上述 common 和 alioth 固定版本。两者的以下三个源文件逐字节一致。

- [generic_arm64_support.c](https://github.com/oosexgang/hakios-xnu-kernel/blob/af2c28996adea7dabcc63fe323a8170e1e8b9dd3/arch/arm64/kernel/generic_arm64_support.c#L10-L15) 把 ml_enable_monitor 留空。
- [sart.h](https://github.com/oosexgang/hakios-xnu-kernel/blob/af2c28996adea7dabcc63fe323a8170e1e8b9dd3/arch/arm64/kernel/ppl/sart.h) 的 sart_bootstrap 也是空实现。
- [kernelsupport.c](https://github.com/oosexgang/hakios-xnu-kernel/blob/af2c28996adea7dabcc63fe323a8170e1e8b9dd3/arch/arm64/kernel/kernelsupport.c#L1-L16) 使用开发板的固定假设回答 ml_device_is_prod_fused，没有读取小米 10 的生产状态。

[上游构建脚本](https://github.com/oosexgang/hakios-xnu-kernel/blob/af2c28996adea7dabcc63fe323a8170e1e8b9dd3/kernel/build.sh#L202-L211)面向通用 BCM2837 目标，并区分内核本体和扩展接口集合。单独照搬三个函数不能证明本项目的 RELEASE_ARM64_UMI 配置与整套平台实现相容。本次实验未加入上述替代实现，保留全部原始导出要求。参见[各调用位置](umi-dma.md)。

## 修正时钟控制器地址范围

[旧版 umi 启动器](https://github.com/EndermanV/hackios-xnu-kernel-umi/blob/eeb043a4fc41fd995aa87db2543250cc0dbde613/devices/xiaomi-mi-10/loader/loader.c#L598-L605)声明的外设窗口下界是 0x00400000。参照 [alioth 的 SM8250 配置](https://github.com/xiongnemo/hakios-alioth27/blob/7a72a4809f6b7bd17fe20ea57b1332deb6298a97/arch/arm64/boot/dts/alioth/soc.dtsi#L174-L185)，重新检查了小米 10 的三份 Kona 参考设备树。它们都将全局时钟控制器描述为 0x00100000 开始、长度 0x001f0000。安卓真机可见同地址节点和 gcc-kona 驱动链接。

启动器、设备描述和内核检查现统一使用半开区间 [0x00100000, 0x40000000)。GICv3 的两个绝对基址仍为 0x17a00000 和 0x17a60000，相对偏移随之改变。这里只修正传递给内核的描述，未访问时钟寄存器、打开外设或更改手机。旧范围与新范围配旧偏移这两组样本都应被拒绝。

## 复查主板和链接

将 U、D、XNU 设为[参考目录](porting.md)和原始 XNU 目录。COMMON 使用上表 HakiOS common 的固定提交。只使用相应版本的工具和头文件，两个分支的结构体各自编译，禁止交叉解释。这里没有把整个上游内核合并到本项目。

```sh
python3 tools/check_board.py --umi "$U" --common "$COMMON"
python3 tools/build_xnu_probe.py --umi "$U" --common "$COMMON" --xnu "$XNU"
python3 tools/run_xnu_probe.py --common
python3 tools/build_xnu_probe.py --umi "$U" --common "$COMMON" --xnu "$XNU" --kernel-headers "$TREE"
python3 tools/run_xnu_probe.py --common --kernel-headers
```

若使用原分支，构建时将 `--common "$COMMON"` 换成 `--darwin "$D"`，运行时去掉 `--common`。TREE 为[已有 UMI 构建目录](xnu-probe.md)。四个组合各通过相同的 37 组测试。common 生成的板级头文件单独暂存，不覆盖旧构建。

在[内存映射实验](pmap.md)目录下复查。LIST 是该轮 input.list，LOG 是对应 link.log。RUNTIME 是本地构建的 firehose、pthread 对象的共同父目录。LD64 和 NM 分别为 Theos ld64 和 LLVM 20 llvm-nm，REPO 为本仓库绝对路径。输出目录需为新目录。

```sh
python3 "$REPO/tools/link_umi_core.py" "$LIST" \
  "$REPO/out/xnu26-probe/common/kernel-headers" "$RUNTIME" common-report \
  --ld "$LD64" --nm "$NM" --baseline "$LOG"
```

- 本地清单 999 项中替换两个板级对象，另加入四个构建对象和四个运行库对象，总数 1,007。已用 ld64 的部分链接模式生成单一 ARM64 Mach-O 目标文件。common 为 19,128,727 字节，darwin 为 19,128,775 字节。两者都只有 MH_OBJECT 类型，不能交给启动器。
- 在缺少 UMI 平台库和匹配的内核运行库的条件下，保留原有入口、段布局参数、别名和导出清单，分别从原对象列表和合并对象进行最终试链接。两种板级实现的两条路径均失败，全部匹配原有的 3 个直接引用和 67 个仅由导出清单要求的符号。这个结果不验证硬件或二进制兼容性。
- 工具退出码 3 表示复现了相同的失败，2 表示输入或结果异常。不要将输出、运行日志、第三方源文件或系统镜像上传至仓库。
