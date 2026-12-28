# 小米 10 的设备内存访问核对

这一步检查设备发出的内存请求能否按参考配置区分来源。没有设置 SMMU 寄存器、建立页表或向设备授予内存访问权。诊断模块只在电脑上执行，未接入正式内核启动流程。

## 三处直接引用

对[上轮诊断归档](pmap.md)对应的三个目标文件执行 LLVM 20 的 `llvm-objdump -dr`，核对 ARM64 分支重定位与公开源码。以下偏移只对这次编译的对象有效。

| 对象 | 分支偏移 | 仍需核实 |
| --- | --- | --- |
| arm_vm_init.o | 0x1884 调用 ml_enable_monitor，0x1be0 调用 pmap_bootstrap | [切换页表期间的调用顺序](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/osfmk/arm64/arm_vm_init.c#L2164-L2169)。[参考实现](https://github.com/oosexgang/hakios-xnu-kernel/blob/f52ccab49d3ac6e22d2eed7f984e6f76984ef154/arch/arm64/kernel/generic_arm64_support.c)将前者留空。仍需明确 UMI 在进入 XNU 前的处理器和内存保护状态。 |
| pmap.o | 0x10d0 调用 sart_bootstrap | [pmap_bootstrap](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/osfmk/arm/pmap/pmap.c#L2333-L2337)依赖该接口。Apple SART 和骁龙 SMMU 的职责及初始化接口不能直接等同。 |
| kern_mib.o | 0x1ec 调用 ml_device_is_prod_fused | [设备状态读取](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/bsd/kern/kern_mib.c#L753)参与[工程样机状态报告](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/bsd/kern/kern_mib.c#L1099)。不能用安卓版本、解锁情况或驱动状态推断该值。 |

在这条内存初始化路径中，应先弄清 ml_enable_monitor 的平台要求。设备请求检查只覆盖 sart_bootstrap 相关调研中的一部分。三个符号均未替换，保留原有链接错误。

在这个版本的 XNU 中，[cpu.c](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/osfmk/arm64/cpu.c#L1226-L1230) 的 NO_MONITOR 与设置 CPU 恢复入口的条件有关。[arm_vm_init.c](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/osfmk/arm64/arm_vm_init.c#L2164-L2170) 仍调用 ml_enable_monitor。UMI 编译配置定义了前者，不能由此推断后者可省略。[第四版诊断菜单](loader.md)只能观察启动端的部分条件。

## 设备树和手机上看到了什么

三份原厂 Kona 参考树在本次提取的直接映射、节点名、间接映射内容和 UFS 停用标记上结果一致。另有一份元数据条目已跳过。数字为每份树的结果，不把三份相加。

| 控制器 | 声明直接引用的节点 | 直接声明 | 展开掩码并按控制器去重的编号 |
| --- | ---: | ---: | ---: |
| 应用侧 SMMU，0x15000000 | 54 | 93 | 181 |
| GPU 侧 SMMU，0x03da0000 | 6 | 6 | 12 |
| 合计 | 60 | 99 | 193 |

按 [ARM SMMU 设备树绑定](https://android.googlesource.com/kernel/common/+/04d17331ca33744e1426fdeee7ba5e975c4b2239/Documentation/devicetree/bindings/iommu/arm%2Csmmu.yaml)，两格描述中的第二格为匹配掩码。每个编号仅在相应控制器内解释。统计包含停用和测试节点，未解释三个 PCIe 节点的 `iommu-map` 间接映射。没有将一个控制器上的编号套用到另一个控制器。

本次在已授权 USB 连接的标准版 umi 上，仅查询机型和指定 sysfs 链接。两个控制器均绑定 arm-smmu。USB、显示的两个客户端、GPU 的两个客户端共五个，能看到五个不同的 IOMMU 分组。分组编号可能随开机变化，工具不输出具体编号。安卓的分组不证明 XNU 接管后有相同的保护。

**存储必须单独核实。** 三份基础树的内置 UFS 节点均为 disabled，没有直接 iommus 声明。安卓真机可见 ufshcd-qcom 驱动，未读到对应的分组链接。[小米 umi-q-oss 的板级配置](https://github.com/MiCode/Xiaomi_Kernel_OpenSource/blob/db67ca6001320efc1f945c270635434fc403a9d4/arch/arm64/boot/dts/qcom/kona-mtp.dtsi#L60-L87)启用了 UFS 内存设备的物理层与控制器。这个旧分支能说明板级配置可以修改基础树，无法确认当前安卓实际加载了哪份配置。不能由缺失链接推断设备没有保护，也不能据此确定可写分区。

## 离线复现

在仓库根目录使用 Linux 或 WSL、device-tree-compiler、python3-libfdt、Clang 和 ld64.lld。输入仅限有权使用的本地 Android v2 格式参考包。也可用 `--dtb` 后接多个本地 DTB 路径替代 `--boot`。输出文件必须是新文件。

```sh
dest=out/umi26-dma
mkdir -p "$dest"
python3 tools/check_umi_dma.py --boot "$BOOT_IMG" --output "$dest/routes.bin"
clang --target=arm64-apple-ios26.0 -std=c11 -ffreestanding -nostdlibinc -O2 -mgeneral-regs-only \
  -Wall -Wextra -Werror -c kernel/umi26_dma.c -o "$dest/umi26_dma.o"
ld64.lld -arch arm64 -platform_version ios 26.0 26.0 -e _umi26_dma_owner -dead_strip \
  -no_fixup_chains -o "$dest/routes.macho" "$dest/umi26_dma.o"
python3 tools/run_dma_probe.py
```

最后一步需要 Python 的 Unicorn。测试端独立枚举掩码覆盖的编号，再对比 [ARM64 函数](../kernel/umi26_dma.c)返回的本地节点号。193 组匹配和 15 组边界检查通过，覆盖不同控制器复用编号、同节点重复声明、跨节点冲突、字段越界、未知来源和无效输入。节点号只在本次本地输入内有效。上述文件仅供离线测试，不要上传或刷入。

可选的安卓端核对使用 `python tools/probe_android.py --dma`，需要一台已授权的 USB 小米 10。它不读取分区内容，不使用 root，不重启。缺少链接会保留为未观测到的状态。
