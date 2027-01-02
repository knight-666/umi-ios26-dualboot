# XNU 能读到安全扩展清单吗

**小米 10 的虚拟机内核能读取扩展清单、登记合法格式的无代码条目，并在进入信任缓存以前扫描安全扩展。** 原始实验内核缺少预链接内容。新测试只加入自己的描述信息，未包含任何扩展可执行文件。三种情况最终均因缺少 Image4 停机，AMFI 也未注册。

## 参考项目与本机差别

[UniXNU 的预链接说明](https://unixnu.com/zh/concepts/prelink)将源代码编译的内核与原始系统提供的组件分开。[它的 26.5.2 配置](https://github.com/UniXNU/UniXNU/blob/c2ed8a2608a9b2e791ea040fd1b7252d08bdba2c/profiles/os/ipados-26.5.2-23F84/profile.toml#L1-L35)使用同版 XNU 12377.121.6，目标架构为 arm64e。[安全初始化补丁](https://github.com/UniXNU/UniXNU/blob/c2ed8a2608a9b2e791ea040fd1b7252d08bdba2c/patches/xnu-12377/native-security-init.patch)在扩展启动时检查阶段和组件归属，再调用组件自身的初始化代码。该路径需要真实组件。[标准版小米 10 的实测记录](https://unixnu.com/zh/devices/umi)对应 iPadOS 17.7.11。本项目使用 ARM64 ALL，没有把另一机型的地址或扩展套用过来。

## 12 次虚拟机启动的实测结果

每种输入分别用 direct 和 combined 链接，在 2,047 MiB 和 6,335 MiB 下各运行一次。下表每行均重复四次。这里的登记指 XNU 记录了扩展标识，和 Image4 或 AMFI 登记服务是两个步骤。

| 输入 | XNU 读取路径 | 接收集合标识 | 条目初始化 | 登记扩展标识 | 扫描安全扩展 |
| --- | --- | --- | --- | --- | --- |
| 原始空节 | 引导器 | 否 | 未调用 | 0 次 | 1 次 |
| 自编无代码条目 | 预链接 | 是 | 成功 | 成功 1 次 | 1 次 |
| 同样的条目缺失必填标识 | 预链接 | 是 | 失败 | 0 次 | 1 次 |

1. [启动加载器](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/libsa/bootstrap.cpp#L199-L209)按 `__PRELINK_INFO,__info` 的实际长度选择路径。原来的段名存在，节长度为零。新构建只给这一个空节提供固定 XML。其他预链接段仍为空，清单所在页不可执行。
2. 正常条目使用 `org.umi26.catalogue`，没有驱动匹配信息、可执行文件或安全服务标记。负例只改动必填键名，不改变长度。[外层集合读取函数](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/libkern/c++/OSKext.cpp#L10929-L10952)在两种情况下都返回成功。跟踪单条记录的[标识检查](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/libkern/c++/OSKext.cpp#L3034-L3050)、初始化和登记函数的实际返回值，才能区分两者。
3. 虚拟机在 C++ 运行环境初始化后装好安全扩展回调。[策略初始化](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/security/mac_base.c#L359-L378)调用它时 `mac_late` 为 0。[扫描函数](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/libsa/bootstrap.cpp#L505-L555)进入了扩展列表复制函数，没有启动测试条目。到信任缓存初始化时 `mac_late` 已变为 1。没有命中 Image4、AMFI、CoreEntitlements 或 MAC 策略注册入口。
4. [原有启动观察](umi-bsd-boot.md)的检查全部保留。QEMU 只用执行断点、单步和读取寄存器与内存观察，首次到达预期的 panic 入口即结束。未改动内核指令或签名策略。未进入 BSD 和用户态。

## 如何复测

沿用[虚拟机信任诊断配置](umi-bsd-boot.md#本地复测)，使用自己的可信本地构建报告、原始目标文件以及同一套 ld64 与 LLVM 工具。不要用来源不明的构建目录。程序在临时目录中分别重新链接两种测试清单，结束后移除临时构建，不生成手机安装包。

```sh
python3 "$REPO/tools/probe_prelink_catalogue.py" \
  "$LAB/release/BUILD/obj/RELEASE_ARM64_UMI" "$D/report" \
  --ld "$LD64" --nm "$NM" --loader "$REPO/out/umi26-xnu-probe/loader.efi"
```

[测试程序](../tools/probe_prelink_catalogue.py)仅在 12 轮都走完预期路径后输出 BLOCKED 并返回 3。出现新注册、错误回调、返回值不符或不同停机原因均需重新分析。现有构建仍缺[受支持的服务实现和完整链接依赖](umi-trust-readiness.md)。后续要分别确认真实组件启动、服务注册、签名接受和拒绝行为，再验证正常 BSD 和首个用户进程。
