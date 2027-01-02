# Image4 与 AMFI 到底缺在哪一步

**当前内核有接收两项服务的入口。十二份测试内核都没有预链接扩展，编译输入中也没有找到从其他对象调用这两个注册入口的外部引用。** 完整内核还缺的 67 个导出符号与这两项服务的注册是两个问题。单独修好那 67 项不能让服务自行出现。

## 核对依据

[Image4 注册函数](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/libkern/img4/interface.c#L5-L18)和 [AMFI 注册函数](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/libkern/amfi/amfi.c#L5-L15)用来接收提供方传来的接口表。内核自己定义这些函数，仍然需要提供方运行。XNU 在[初始化信任缓存](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/bsd/kern/kern_trustcache.c#L582-L604)时先检查 Image4，再检查 AMFI 和 TrustCache 版本。

- [小米 10](https://github.com/EndermanV/hackios-xnu-kernel-umi/blob/eeb043a4fc41fd995aa87db2543250cc0dbde613/xnu/files/libkern/amfi/miniamfi.c#L253-L264)和[小米 10S](https://github.com/printlndarling/hakios-thyme/blob/c7364b09cd5414f0da9297d5c46e6a0ccfd910c7/kernel/xnu/files/libkern/amfi/miniamfi.c#L253-L264)的 MiniAMFI 源文件都调用了 AMFI 注册函数。在这两个文件内没有找到 Image4 注册调用。仅凭这两处代码无法证实两项服务共同完成了签名验证。项目未引入这两份实现。
- [UniXNU 的 iPadOS 26.5.2 配置](https://github.com/UniXNU/UniXNU/blob/71222d64edd2abc26488368adf49898a08c5b0ed/profiles/os/ipados-26.5.2-23F84/profile.toml#L29-L35)列出了 AppleImage4 与 AppleMobileFileIntegrity，并单独指定了早期安全服务初始化。当前小米 10 实验的目标为 ARM64 ALL，不能据此推断其他架构的扩展可以直接使用。

## 本地结果

[只读检查器](../tools/audit_trust_link.py)逐组检查两份完整链接失败日志、合并的内核对象、原始链接输入和最终的 direct、combined 独立镜像。检查了六组构建，每组两份镜像。

| 构建 | 输入对象数 | Image4 注册入口的外部引用 | AMFI 注册入口的外部引用 | 空预链接段数（每份镜像） |
| --- | ---: | ---: | ---: | ---: |
| UMI 地址诊断 | 1,018 | 0 | 0 | 7 |
| QEMU virt 信任诊断 | 1,018 | 0 | 0 | 7 |
| QEMU 单文件根盘 | 1,019 | 0 | 0 | 7 |
| QEMU 双文件根盘 | 1,019 | 0 | 0 | 7 |
| QEMU 三级文件树根盘 | 1,019 | 0 | 0 | 7 |
| QEMU [用户程序测试盘](umi-init-read.md) | 1,019 | 0 | 0 | 7 |

六组的结果还包括以下细节。

1. 以 `all-kpi.exp` 中含 img4、image4、amfi、trustcache 或 trust_cache 的名称为检查范围，共 25 项。合并内核对象全部定义了这些符号。两种完整链接日志均缺 67 个仅由导出清单要求的符号，与这 25 项没有交集。按名称选择的范围无法涵盖提供方的全部依赖。
2. 两项注册函数的外部引用数均为 0，作为对照，随机数注册入口有 1 项引用。另有 4 项引用 Image4 接口表指针、8 项引用 AMFI 接口表指针。引用表指针可以是读操作，不能证明注册完成。同一对象内部调用、间接调用可能不出现在外部引用中。
3. 最终独立镜像里仍能找到上述 25 项，全部为内部符号。每份镜像只对外导出 `__start`。按 XNU 的[预链接段定义](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/libkern/libkern/prelink.h#L32-L57)和[内建扩展登记逻辑](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/libkern/c++/OSKext.cpp#L1106-L1128)，仅有段名不能证明内容存在。本轮七个相关段在文件和内存中的长度都为零。
4. 把本次 XNU 编译生成的 `interface.o` 和 `amfi.o` 作为反例单独检查。两者分别定义对应的注册函数，均未导入它。它们与合并内核已有的外部定义分别重叠 2 和 4 项。没有重复链接或执行它们。

## 小米 10 旧版注册过程实测

[UniXNU 的安全说明](https://unixnu.com/concepts/security)描述了保留 AppleImage4 和 AMFI 组件的方式。小米 10 和 10S 参考源码里的 MiniAMFI 则有自己的启动注册函数。能否借用旧版接口，取决于目标内核实际会调用哪些方法、各方法的位置和实现。

[离线实验](../tools/probe_reference_registration.py)只接受与本地已检查构建摘要一致的开发内核。先核对启动表中的阶段号 16、初始化函数地址和参数，再用 Unicorn 2.1.4 单独执行旧内核自己的初始化函数及注册入口。第一次只观察到向 AMFI 指针写入一次接口表地址。再次调用时，执行到 panic 入口即停止，原值未被改写。两次观察中 Image4 指针始终为零。只运行了选定的这两个函数，不能据此判断参考系统在其他阶段的注册状态，也没有执行策略回调。

旧表长 472 字节，TrustCache 版本为 3。其 UUID 查询函数在子表偏移 88。[目标布局](ram-trust-abi.md)的表长为 528 字节，TrustCache 版本为 4，同一函数在偏移 96。XNU 启动时检查的最低版本为 2，通过这项数字比较仍可能调错函数。目标工程按编译时布局核对，未把旧表交给新内核。单独检查旧版 miniamfi.o 还发现它需要的 4 个外部符号中有 3 个不在当前合并内核对象里。

复测时将 REFERENCE 指向已获授权、本地构建的未剥离参考内核。返回 3 表示观测到预期的旧版注册行为，兼容性仍被阻断。命令不会写入内核文件或启动手机。

```sh
python3 tools/probe_reference_registration.py "$REFERENCE" --nm "$NM"
```

配套的权限解析对象提供了上述三个函数，另有两项依赖在合并内核中没有定义。详见[组件组检查与新版注册入口实测](umi-registration-abi.md)。

## 怎样复查

使用[本地链接报告](ram-trust.md)和生成它的原始构建目录。报告中的 `objects.list` 指向本地绝对路径，仅在自己信任的构建目录内使用。以下命令只读取文件，调用本地 LLVM 符号工具，不启动手机或虚拟机。

```sh
build="$LAB/release/BUILD/obj/RELEASE_ARM64_UMI"
python3 "$REPO/tools/audit_trust_link.py" "$D/report" "$build/all-kpi.exp" --nm "$NM"
```

如需复核上面的反例，在命令后添加 `--image4 "$build/libkern/RELEASE/interface.o" --amfi "$build/libkern/RELEASE/amfi.o"`。也可单独检查有权使用并且来源可信的本地 ARM64 ALL 可重定位对象或未链接的扩展包。检查器仅汇总架构、注册函数导入和定义、候选组件与内核导入导出名称的差异。其他库可以提供部分依赖，名称一致也不能证明函数签名或内存布局相符。

检查成功时输出 JSON 并以 3 表示无扩展诊断构建仍缺启动条件。无法核对文件或遇到新布局时退出 2。它不会把候选对象加入镜像，也不会宣告服务通过验证。后续仍需把[接口布局](ram-trust-abi.md)、[运行时内存](ram-trust-storage.md)、[启动期注册状态](ram-trust.md)与合法样本和应被拒绝的无效样本分别验证。
