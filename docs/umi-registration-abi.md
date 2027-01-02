# 小米 10 的安全组件能接进新版 XNU 吗

**新版内核的三个登记入口已在独立 ARM64 程序中实测。小米 10 的启动镜像仍缺少能提供服务的组件。** 下面三个问题要分开判断。

## 一、组件能用于哪种处理器

[UniXNU 的配置说明](https://unixnu.com/zh/porting/arm64e)要求所有参与启动的核心具备并能使用指针认证。[26.5.2 配置](https://github.com/UniXNU/UniXNU/blob/c2ed8a2608a9b2e791ea040fd1b7252d08bdba2c/profiles/os/ipados-26.5.2-23F84/profile.toml#L1-L35)选择 arm64e，和当前实验内核 ARM64 ALL 不同。此前[小米 10 真机记录](umi-features.md)中的核心 0 和 7 未报告相应能力，尚无完整的硬件支持证据。[小米 10 至尊版记录](https://github.com/ClEirayiya/MI10U-ios26/blob/d7ed7c3eb49ef293559cb31c5b78ede7ccd3a3a0f90537cc04be37140a5fc582/docs/cas-ios26-status.md)描述了 iOS 26 用户态的运行结果，不能据此认定同一套原版安全扩展可在标准版上加载。

[本地检查器](../tools/trust_arch.py)接受可信的单架构或通用 Mach-O 目标文件和扩展包。核对切片边界、内部架构、iOS 设备平台与最低系统版本。仅选择原文件中已经存在的 ARM64 ALL 切片。遇到指针认证重定位、认证节或尚未支持的链式修复信息则停止。重定位编号对照 [LLVM MachO.h](https://github.com/llvm/llvm-project/blob/main/llvm/include/llvm/BinaryFormat/MachO.h)。检查器不会转换指令、修改签名或装载扩展。静态筛查不能排除所有不兼容指令。

用 Clang 分别生成 arm64 和 arm64e 目标文件，让两份文件引用不同名称，再用 llvm-lipo 将两者打包。自动测试验证了工具取出的字节与 ARM64 原件一致，导入名称只来自该切片。单独提供 arm64e、模拟器或 macOS 架构样本时均不接受。

## 二、旧版小米 10 的组件还缺什么

在[本地链接检查器](../tools/audit_trust_link.py)中加入配套文件，逐项比对名称。下表只统计编译目标文件之间的外部符号。没有把旧组件链接到目标内核。

| 小米 10 参考构建 | 对外依赖名称 | 组内解决 | 目标合并内核中仍缺少 |
| --- | ---: | ---: | ---: |
| miniamfi.o | 4 | 0 | 3 |
| 加上 miniamfi_entitlements.cpo | 13 | 3 | 2 |

配套文件提供了原来缺少的三个权限解析函数，也带来了其他依赖。组内去重后还需 13 个外部名称，目标合并内核没有定义其中的 `_KHEAP_DATA_BUFFERS` 和 `___zone_site_register`。另外，13 个名称中有 4 个不在原始导出请求清单中。缺少定义和缺少导出可以重叠，不能相加。

后续按[目标内核的内存配置重新编译](umi-heap-trust.md)后，权限解析文件不再缺少这两个名称。下文的旧文件对照结果保留，用来区分版本与构建差异。

两份对象都标记为 iOS 16.5 起的 ARM64 ALL。即使名称全部匹配，[旧版 TrustCache 的布局](ram-trust-abi.md)依然不同。也没有在这组对象中获得 Image4 服务。作为对照，目标构建的 interface.o 自己定义了 Image4 登记入口，重复加入它无法提供验证功能。

## 三、新版内核接收登记的代码是否正常

使用当前 RELEASE_ARM64_UMI 构建的原始 [Image4](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/libkern/img4/interface.c#L5-L18) 和 [AMFI](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/libkern/amfi/amfi.c#L5-L25) 两个目标文件。核对文件摘要后，将它们和[按目标头文件编译的测试调用方](../tests/umi_registrar.c)链接到临时的独立程序。调用方以 iOS 26.0 为目标，两个接收方对象的最低版本标记为 16.5。该程序没有操作系统和策略执行环境。

[测试](../tools/probe_umi_registrars.py)仅在 Unicorn 的独立内存中运行，给每次调用传递不同的标记。标记没有对应的内存页，无法提供任何服务或回调。每次都核对实际调用目标、参数、写入次数和整个数据页。代码只读可执行，数据和栈不可执行。

- Image4、AMFI、CoreEntitlements 三个接收入口共有 6 种先后顺序。每种分别重复登记三者之一，共 18 组。
- 首次共 54 次登记，每次只写入自己的位置。18 次重复请求均抵达 panic 入口，未覆盖旧值。模拟器在进入 panic 前停止。
- 这些顺序用于测试接收函数的独立性。真实扩展仍有依赖和时序约束。实验没有加载服务、执行签名验证或启动 BSD。

## 如何复测

使用[本地虚拟机构建](umi-bsd-boot.md#本地复测)及同一版本的 Clang、LLVM、ld64 和 Unicorn 2.1.4。只读取自己有权使用的本地构建。两个工具在确认预期阻碍后返回 3。文件、架构或执行行为不符时不接受结果。

```sh
python3 "$REPO/tools/probe_umi_registrars.py" "$LAB/release" --ld "$LD64" --nm "$NM"

build="$LAB/release/BUILD/obj/RELEASE_ARM64_UMI"
python3 "$REPO/tools/audit_trust_link.py" "$D/report" "$build/all-kpi.exp" --nm "$NM" \
    --image4 "$build/libkern/RELEASE/interface.o" \
    --amfi "$OLD/miniamfi.o" --amfi-part "$OLD/miniamfi_entitlements.cpo"
```

OLD 指向本地旧版构建的 libkern/DEVELOPMENT。检查器只给 LLVM 符号工具提供已核对的临时切片，结束后移除。启用可选测试时将 UMI26_RECEIVER_TREE 设为目标 XNU 源码树，将 UMI26_RECEIVER_LD 设为 ld64 路径。仓库不包含组件二进制、程序镜像或系统文件。
