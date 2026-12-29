# 小米 10 的 Image4 和 AMFI 注册诊断

**当前实验内核在信任缓存初始化前缺两项服务。** Image4 提供验证所需的运行环境，AMFI 提供管理受信任代码清单的接口。缺任意一项，这条启动路径都走不下去。四次模拟启动都停在同一个位置。后续[手机 U6 测试](umi-usb-report.md)只验证了诊断回传和返回安卓，没有运行 XNU。

## 这次如何确认

使用 XNU 12377.121.6 的独立内核，不加载外部扩展。QEMU virt 配置使用模拟的 GICv3 和定时器。直接链接与合并链接各运行 2,047 MiB、6,335 MiB 两组。

1. 从启动开始，QEMU 用硬件执行断点监测两个注册函数。四次都没有进入这两个函数。
2. 在 EARLY_BOOT 的心跳任务排队后，[内核诊断](../kernel/umi26_trust.c)分别读取两个服务。日志新增两行，每行 16 字节，发布后长度为 128 字节，心跳仍为 6。日志不记录地址、签名或密钥。
3. [模拟器探针](../tools/probe_ram_mmu.py)在诊断函数入口和信任缓存初始化入口分别核对注册状态。两个时点的 img4if 和 amfi 都为空，与日志一致。测试停在初始化函数第一条指令前。没有执行签名验证。

另用小米 10 地址配置运行四次，均按计划在访问实际中断控制器前停止。旧版 96 字节日志也通过四组随机数回归测试。以上都是电脑测试。

两套新构建各有 1,018 个链接输入。用 llvm-nm 检查外部未定义符号，两套都能找到随机数注册调用的引用，未发现对 img4_interface_register 或 amfi_interface_register 的直接外部引用。同一对象内的调用和间接调用可能不出现在这项统计中，运行时检查用于补充这项证据。

## 接口对照

[当前 XNU 分支](https://github.com/apple-oss-distributions/xnu/blob/xnu-12377.121.6/bsd/kern/kern_trustcache.c#L564-L602)先检查 Image4，再检查 AMFI 的 TrustCache 版本至少为 2。只看第一条错误会漏掉第二项。

| 检查项 | 诊断读取的内容 | 结果的含义 |
| --- | --- | --- |
| [Image4](https://github.com/apple-oss-distributions/xnu/blob/xnu-12377.121.6/libkern/libkern/img4/interface.h) | 本地头文件版本 20，版本一致才读默认运行环境 | 版本不一致时提示复查。版本相等是本诊断的保守限制 |
| [AMFI](https://github.com/apple-oss-distributions/xnu/blob/xnu-12377.121.6/libkern/libkern/amfi/amfi.h) | 本地 AMFI 头文件版本 7，TrustCache 头文件版本 4。只在 TrustCache 版本为 4 时检查 loadModule、load、query、getCapabilities 和 checkRuntimeForUUID | [四版实测](ram-trust-abi.md)发现版本 3 与 4 的 UUID 查询位置不同。版本门槛只用于诊断，未改变 XNU 原有检查 |

日志中的 missing 表示未注册，check ABI 表示版本需复查，no API 表示缺少所查入口，present 只表示入口存在。头文件版本不代表已经安装的服务版本。

[小米 10 的 MiniAMFI](https://github.com/JopangJovan/hackios-xnu-kernel-umi/blob/30cc789da2fab3bce00bdcc8b9d016ae9df4f9d7/xnu/files/libkern/amfi/miniamfi.c)和 [HakiOS common 的 MiniAMFI](https://github.com/oosexgang/hakios-xnu-kernel/blob/af2c28996adea7dabcc63fe323a8170e1e8b9dd3/security/amfi/miniamfi.c)都能看到 AMFI 注册和上述四个字段。两份文件中均未找到 Image4 注册调用。[小米 10 至尊版的进度记录](https://github.com/ClEirayiya/MI10U-ios26/blob/d7ed7c3eb49ef293559cb31c5b78ede7ccd3a3a0f90537cc04be37140a5fc582/docs/cas-ios26-status.md)可用于对照启动阶段。此次检查的公开材料中，尚未找到可以在本配置复现完整验签的两项服务组合。

本地构建使用的五份 TrustCache 兼容头文件与 XNU 8796.121.2 相同，见[来源校验](../tools/prepare_umi_xnu.py)。目前已在编译时核对 14 个共用函数签名和部分结构布局。还需要有授权且支持真实验证的实现，核对提供方的实际构建配置和注册时机，再用合法签名样本与应拒绝的无效样本测试。此次没有引入外部验证实现，也没有修改安全策略。

## 复现

按[中断实验](ram-irq.md)准备环境，按[随机数实验](ram-rng.md)设置 COMMON。新版诊断还会检查[可写运行时内存](ram-trust-storage.md)，需要原 Linux 构建使用的兼容头文件和 llvm-objcopy。请使用新目录重新编译。

```sh
cd "$LAB"
D=$(mktemp -d "$LAB/trust-virt.XXXXXXXX")
python3 "$REPO/tools/build_umi_platform.py" "$LAB/release" "$ALIOTH" "$D/obj" --virt-irq
python3 "$REPO/tools/link_umi_core.py" mm-final/input.list "$TOUCH" "$RUNTIME" "$D/report" \
    --touch --ram-platform "$D/obj" --ld "$LD64" --nm "$NM" --baseline "$BASELINE" \
    --common-crypto "$COMMON/crypto"
```

完整扩展检查仍缺 67 个符号，链接脚本返回 3。确认两个独立内核都已生成后再执行诊断。

```sh
python3 "$REPO/tools/probe_ram_mmu.py" "$D/report/standalone" --nm "$NM" \
    --loader "$REPO/out/umi26-xnu-probe/loader.efi" --virt-irq --check-rng --check-trust
```

本版本预期输出四条诊断 PASS，最后报告 BLOCKED 并返回 3，表示两项服务仍缺失。如果监测到注册、状态变化或日志不一致，探针会提前报错，需复查新实现。内核、第三方源码和运行日志均留在本地。
