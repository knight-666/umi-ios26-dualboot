# 小米 10 内核本体的离线链接

本次在[触屏实验](umi-touch.md)的基础上，单独构建了一个不提供外部内核扩展接口的 ARM64 实验版本。它能在电脑上进入第一颗 CPU 的启动代码。没有验证手机上的内存保护、页表切换、系统挂载、桌面或 Android 双启动。文件不可刷写。

后续的[页表切换和心跳实验](ram-heartbeat.md)使用同一构建命令，增加一个心跳对象，并替换临时构建目录里的启动对象。下文的对象数和文件大小保留为加入心跳前的基线。

## 参考项目和区别

[小米 10 至尊版](https://github.com/ClEirayiya/MI10U-ios26#readme)的作者报告同一款芯片可以进入系统。该项目以已有内核树为基础，不能凭启动截图推断三个接口的实现。[K40 构建脚本](https://github.com/xiongnemo/hakios-alioth27/blob/7a72a4809f6b7bd17fe20ea57b1332deb6298a97/kernel/build.sh#L201-L205)区分内核构建和外部扩展接口检查。[HakiOS common 对照](common26.md)记录了通用主板所用的空函数和固定状态。

这里沿用现有的 RELEASE_ARM64_UMI 实验配置，先检查全部导出，再做单独的静态链接。没有修改上游源码树、手机分区或原有的导出清单。

## 三处直接依赖

| 接口 | 实验版本的行为 | 尚未证明的事项 |
| --- | --- | --- |
| ml_enable_monitor | [仅在非 Apple、没有配置 XNU_MONITOR、没有 SPTM 的 UMI 目标上编译](../kernel/umi26_platform.c)。在[切换内核页表之后](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/osfmk/arm64/arm_vm_init.c#L2164-L2171)读取当前运行级别、MMU 和缓存状态、16 KiB 页配置及 TTBR1。检查根地址是否等于本次 XNU 分配的 cpu_ttep，不匹配就停止。 | 没有启用 Apple 的监控器。这些读数不证明安全世界、内存隔离或整机启动正确。 |
| sart_bootstrap | [检查早期平台和外设描述](../kernel/umi26_platform.h)。只接受指定 GIC 以及可选的无寄存器 SDX55 描述。发现意外 SART、存储节点、重复控制器或不匹配的布局就停止。 | [Apple SART](https://github.com/torvalds/linux/blob/master/drivers/soc/apple/sart.c)负责过滤设备内存请求。检查设备描述无法确认真机 DMA 状态，未编程高通 SMMU，没有新增 DMA 映射。 |
| ml_device_is_prod_fused | 这个版本只有 [kern_mib.c 的工程样机状态查询](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/bsd/kern/kern_mib.c#L1089-L1108)消费该读数。[在固定版本的临时编译副本中](../tools/build_umi_platform.py)，保留只读查询并返回 ENOTSUP，不再请求不存在的 Apple 平台读数。 | 没有读取或推断小米熔丝状态。依赖这一查询的用户程序可能不能接受“不支持”。 |

常规内核构建仍缺[平台组件](xnu-native.md)。本次实验继续使用[单独编译的 pmap](pmap.md)，没有替代常规构建。早期检查失败时会触发异常，真机上可能黑屏或卡住。

## 结果和边界

1. 1,012 个对象合并成功。逐对象与先合并再链接两种方式都从 70 项缺失变为 67 项。三个直接引用全部消失，其余 67 项及类别与原始清单一致。保留完整扩展接口的两次链接仍失败。
2. [单独链接](../tools/ram_executable.py)只公开 __start，不附带外部扩展符号集，保留原别名、段权限、入口和静态链接要求。两份 ARM64 MH_EXECUTE 分别为 15,352,248 和 15,334,860 字节，均无未定义引用。链接最低版本仍是原实验的 16.5，部分组件按 26.0 编译。不能据此认定完整 iOS 26.6.2 已编译成功。
3. 两份文件的初始 PC 都是 0xfffffff007320488，第一条指令跳至 0xfffffff00732205c。检查了段边界、16 KiB 对齐、禁止可写且可执行的段、入口指令和关键函数。Clang 对原始 BSD 源码的 perflevel 指针转换保留一条警告。链接器报告缺少系统框架搜索目录。
4. [入口测试](../tools/probe_ram_entry.py)只映射代码和模拟启动参数。在 Unicorn 中执行真实文件的前 27 条指令，核对启动参数地址、虚拟与物理基址、内存长度、初始页表地址和栈。此时还未进入新平台函数。两份文件均通过 2048 MiB 和 6335 MiB 两组模拟启动参数。四种[组件构建](xnu-probe.md)各通过 57 组模拟检查，包括 5 组针对[第四版现场读数](loader.md)和监控条件的测试。未在真机上运行新内核。

## 本地复查

使用[触屏实验](umi-touch.md)原有环境，在 PATH 中提供 Clang 20。TOUCH 指向该实验输出的七个对象所在目录，BASELINE 指向该实验保留全部导出要求的 direct.log，工具需要核对其三个原始直接引用。入口测试使用 Unicorn 2.1.4。

```sh
cd "$LAB"
D=$(mktemp -d "$LAB/platform.XXXXXXXX")
python3 "$REPO/tools/build_umi_platform.py" "$LAB/release" "$ALIOTH" "$D/obj"
python3 "$REPO/tools/link_umi_core.py" mm-final/input.list "$TOUCH" "$RUNTIME" "$D/report" \
    --touch --ram-platform "$D/obj" --ld "$LD64" --nm "$NM" --baseline "$BASELINE"
```

本次返回值 3 仍表示完整接口检查失败。只有看到两份单独链接成功的报告后，才可在电脑上执行以下入口测试。

```sh
python3 "$REPO/tools/probe_ram_entry.py" "$D/report/standalone" --nm "$NM"
```

本仓库不发布内核二进制、系统卷、固件、第三方源码副本或设备日志。第四版中文菜单与以上文件独立，只读取菜单阶段的硬件信息。
