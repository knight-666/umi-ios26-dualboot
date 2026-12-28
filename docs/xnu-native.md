# 小米 10 标准版的 XNU 编译记录

**状态：链接未完成，没有可启动内核。** 实验用 [Apple xnu-12377.121.6](https://github.com/apple-oss-distributions/xnu/tree/ac9718fb1af618d5ce8678d0dc6e8a58f252216f) 交叉编译 ARM64。目标是研究 iOS 26.6.2。尚未证明这份公开源码、编译选项和配套库与 23G90 完全匹配。整个实验在电脑上完成。

下文保留首次构建的输入和结果。后续 [DriverKit 重编](driverkit.md) 替换了旧的 IIG 产物，未解析符号减少至 203 个。另见[独立内存映射实验](pmap.md)。

## 两个原始问题

| 问题 | 参考项目的做法 | 本项目的验证 |
| --- | --- | --- |
| Apple 没有 UMI 配置 | [小米 10 至尊版](https://github.com/ClEirayiya/MI10U-ios26/blob/d7ed7c3eb49ef293559cb31c5b78ede7ccd3a3a0f90537cc04be37140a5fc582/scripts/build_boot_img.py#L12-L28)和 [K30 Pro](https://github.com/luuu20309/k30pro-ios26-port/blob/9020f21808e24717cfff3506981632241d4b81c6/scripts/build_boot_img.py#L12-L28) 的打包脚本引用已有的 `RELEASE_ARM64_BCM2837` 目录，还依赖作者电脑上的其他构建结果。[HakiOS](https://github.com/oosexgang/hakios-xnu-kernel/blob/f52ccab49d3ac6e22d2eed7f984e6f76984ef154/drivers/board/board.c) 通过启动器给出的主板名选表 | 独立生成 `RELEASE_ARM64_UMI`。采用 8 个 CPU、3 组、64 字节缓存行和 GICv3 的编译配置。主板表只含 umi，早期检查仍限定单核。未验证多核与休眠恢复 |
| Linux 没有 Apple codesign | [K60 Pro 构建脚本](https://github.com/1527183723/k60pro-ios26-adaptation/blob/f819a695aef99f453ba3bfaa92d16bc39bae6ae5/xnu26/build-macos.sh) 采用 macOS 工具链。[HakiOS](https://github.com/oosexgang/hakios-xnu-kernel/blob/f52ccab49d3ac6e22d2eed7f984e6f76984ef154/kernel/build.sh) 在 Linux 上分开处理主机工具和目标工具 | [Apple 的 SETUP 规则](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/SETUP/config/Makefile#L19-L23) 使用 HOST_CODESIGN。只对指定目录的六个 x86-64 Linux ELF 程序用本机密钥生成独立签名，六个都通过 OpenSSL 验证。该工具拒绝 Mach-O。它不提供 Apple 签名，也不改变手机上的校验 |

## 实际编译结果

1. XNU 的 `PE_init_platform` 在初始化设备树后调用 [umi26_check_early](../kernel/umi26_early.c)，再继续原来的识别流程。结果写入供调试器查看的 `umi26_early_result`，初始值为 -1。这里没有故障回退和真机日志。已用 LLVM 检查 `pe_init.o`、`umi26_early.o` 和 `umi26_board.o` 的函数引用与定义。
2. 基础配置生成 981 个分组件目标文件和 4 个链接辅助目标文件。原生 make 进入 LD，LLVM 链接器拒绝平台版本和架构参数。Apple 规则还需要 [libUMI.os.RELEASE.a](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/makedefs/MakeInc.def#L1147-L1156) 和 libcc_kext，实验环境没有这两项。单独用 Theos ld64 检查现有对象的依赖，报告 389 个未解析符号。
3. 扩展配置把 [OSFMK 的 ARM64 公开源文件](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/osfmk/conf/files.arm64)纳入清单，保留 PPL 与 SPTM 原有条件。骁龙不使用 Apple 专属的 CPU 寄存器调优。编译得到 `start.o` 中的 `__start`、`locore.o`、`cswitch.o`、`pcb.o` 等 16 个新增对象。未验证启动时的寄存器状态、物理地址、冷启动或恢复路径。
4. 本轮清单共 1,006 项，实际得到 1,001 个 Mach-O ARM64 目标文件，已核对静态归档成员。使用新清单做诊断链接后，原有缺口减少 83 个，新增 9 个，剩 **315 个未解析符号**。诊断只统计现有输入，在缺少上述两项库时保留未解析符号错误。它不会产生可供手机启动的镜像。

### 首次构建的缺口

- `pmap.o` 在 [pmap.c](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/osfmk/arm/pmap/pmap.c#L85-L89) 遇到缺少的 `arm64/ppl/sart.h`。同目录的 `uat.h` 也缺失。另有 `amcc_rorgn_ppl.c`、`amcc_rorgn_ppl_amcc.c`、`amcc_rorgn_common.c`、`amcc_rorgn_pv_ctrr.c` 四份源文件不在这份公开树内。需要匹配平台的内存管理和保护实现。
- 旧 Linux 工具拿到了预生成的头文件，19 个 IIG 编译单元中只有 2 个有对应的实现文件，其中仍含占位代码。其余为空。首次链接缺 IOMemoryMap、IOUserClient、IOUserServer 等方法。后续已通过 Xcode 重新生成这些文件。目标文件数量不能换算成完成百分比。
- `--interfaces` 只导入八份逐个核对过的头文件。五份 TrustCache 头与 [Apple 旧版公开文件](https://github.com/apple-oss-distributions/xnu/tree/xnu-8796.121.2/EXTERNAL_HEADERS/TrustCache) 逐字节相同。另外三份提供前置声明和 Apple 公开的浏览器权限键名，涉及[宿主](https://developer.apple.com/documentation/bundleresources/entitlements/com.apple.developer.web-browser-engine.host)、[渲染](https://developer.apple.com/documentation/bundleresources/entitlements/com.apple.developer.web-browser-engine.rendering)、[网络](https://developer.apple.com/documentation/bundleresources/entitlements/com.apple.developer.web-browser-engine.networking)和[网页内容](https://developer.apple.com/documentation/bundleresources/entitlements/com.apple.developer.web-browser-engine.webcontent)。仅能验证编译，不能确认二进制兼容性。未导入第三方信任策略实现。

## 在已有 Linux 构建环境中复查

使用 x86-64 Linux、Bash、tcsh、Python 3.10 以上、Clang、OpenSSL、LLVM 18 的 llvm-ar/llvm-nm 及单独解包的 LLVM 20。需要先有以下本地输入，脚本不下载 SDK，不写入手机。

- `XNU` 是上述 Apple 源码目录，`U`、`D` 为[参考版本表](porting.md)中的源码路径。另设 `UMI_ENV` 指向旧版 Linux XNU 工程的 xnu-env.sh，提供 xcrun、MIG、Theos ld64、平台路径和配套库。实测使用本地 [UMI 工程](https://github.com/JopangJovan/hackios-xnu-kernel-umi/tree/30cc789da2fab3bce00bdcc8b9d016ae9df4f9d7) 的 iPhoneOS 16.5 SDK 环境。工具链的最低目标版本仍为 16.5。
- 在独立无空格的 Linux 路径 `LAB` 下，`llvm20/usr/lib/llvm-20/bin` 提供 clang、clang++ 和 ld64.lld，动态库位于 `llvm20/usr/lib/x86_64-linux-gnu`。使用现有合法 SDK 中的 Kernel.framework/Headers/DriverKit，保持 `deps/MacOSX26.5.sdk/System/Library/Frameworks/...` 目录结构，旧版头文件由 `deps/MacOSX13.3.sdk` 提供。
- 下例在仓库顶层执行。所有路径变量使用绝对路径。仅在全新的实验目录初始化一次。每次构建保留 make 失败状态。报告工具即使成功生成静态库，只要缺对象或内核也会返回非零。

```bash
REPO="$PWD"
export UMI_ENV
mkdir -p "$LAB/deps/host/bin" "$LAB/deps/iig-impl"
cp -R "$D/kernel/deps/hostinc" "$LAB/deps/"
install -m755 "$D/kernel/host/"{xnu-clang,iig} "$LAB/deps/host/bin/"
ln -s xnu-clang "$LAB/deps/host/bin/xnu-clang++"
ln -s "$LAB/llvm20/usr/lib/llvm-20/bin/ld64.lld" "$LAB/deps/host/bin/ld64"
cp "$D/kernel/deps/iig-impl/OSObject.iig.cpp" "$D/kernel/iig-impl/IOExtensiblePaniclog.iig.cpp" "$LAB/deps/iig-impl/"
install -m755 tools/sign_linux_setup.py "$LAB/"
(umask 077; test ! -e "$LAB/host-key.pem" && openssl genpkey -algorithm EC -pkeyopt ec_paramgen_curve:prime256v1 -out "$LAB/host-key.pem")
openssl pkey -in "$LAB/host-key.pem" -pubout -out "$LAB/host-pub.pem"
python3 tools/prepare_umi_xnu.py --xnu "$XNU" --umi "$U" --darwin "$D" \
  --interfaces "$D/include/external" --dest "$LAB/release"
cd "$LAB"
bash "$REPO/tools/build_umi_xnu.sh" >base.log 2>&1
```

确认基础构建已到 LD，保留它生成的 .LDFLAGS。扩展实验在同一份临时源码中只追加一次平台模块，方便比较前后的链接输入。也可以在新目录首次准备时使用 `--platform-sources`，但前述编译错误会使 make 在生成链接参数之前停止。

```bash
PYTHONPATH="$REPO" python3 -c 'from pathlib import Path; from tools.prepare_umi_xnu import platform_sources; platform_sources(Path("release"))'
bash "$REPO/tools/build_umi_xnu.sh" >expanded.log 2>&1
python3 "$REPO/tools/report_umi_xnu.py" release/BUILD/obj \
  --archive umi26-partial.a --filelist available.txt
bash "$REPO/tools/diagnose_umi_link.sh"
```

报告从当前生成的 Makefile 读取 OBJS，避免把上一次链接留下的清单当成新结果。归档、清单和 diagnostic 目录都只供本地调试。请勿提交密钥、SDK、含本地路径的日志或二进制文件。独立组件的 19 项模拟测试见[测试说明](xnu-probe.md)，它们不覆盖整机启动。
