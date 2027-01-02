# 旧版权限解析文件的内存依赖和 TrustCache 版本

**同一份权限解析源码按目标 XNU 配置重新编译后，之前缺失的两个内存符号都消失了。** 新目标文件的 11 个外部名称在合并内核中都有定义。仅做了静态核对，未将解析文件装入内核。正常启动仍缺少 Image4 与 AMFI。

## 两个缺失符号从哪里来

[小米 10 参考源码](https://github.com/JopangJovan/hackios-xnu-kernel-umi/blob/30cc789da2fab3bce00bdcc8b9d016ae9df4f9d7/xnu/files/libkern/amfi/miniamfi_entitlements.cpp#L43-L57)和[小米 10S 参考源码](https://github.com/printlndarling/hakios-thyme/blob/c7364b09cd5414f0da9297d5c46e6a0ccfd910c7/kernel/xnu/files/libkern/amfi/miniamfi_entitlements.cpp#L43-L57)的文件对象标识相同。解析器给文本多申请一个字节放结束符，用完后按相同大小释放。[UniXNU 的 XNU 12377 移植](https://github.com/UniXNU/UniXNU/blob/c2ed8a2608a9b2e791ea040fd1b7252d08bdba2c/patches/xnu-12377/native-4k-shared-region-slide.patch#L245)也使用内核的按字节分配接口。

| 旧目标文件的依赖 | 核对结果 |
| --- | --- |
| `_KHEAP_DATA_BUFFERS` | 同一个 `kalloc_data` 和 `kfree_data` 调用在[目标版头文件](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/osfmk/kern/kalloc.h#L534-L566)中选择 `KHEAP_DATA_PRIVATE`，适用于此处的内核私有字节缓冲区。 |
| `___zone_site_register` | [分配位置统计](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/osfmk/kern/zalloc.h#L2516-L2528)受[构建配置](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/osfmk/mach/vm_types.h#L267-L282)控制。旧版 DEVELOPMENT 对象需要它，本次 RELEASE 构建不产生该引用。 |

本轮保留所有分配、释放调用和目标配置。没有修改 XNU 导出表、添加空函数或在不同的内存池之间强行建立别名。**这个结论只适用于该解析文件。** 同名符号不能证明所有参数和运行行为都兼容。

## XNU 实际分配和释放验证

[虚拟机测试单元](../tests/umi_heap.c)在 EARLY_BOOT 期间分两轮申请 1、16、256、4,096、4,097、16,384 和 16,385 字节，大小包括末尾的零字节。每次写入再读回全部内容，并按原大小释放。只使用自编测试数据。

[观察程序](../tools/probe_umi_heap.py)在测试期间跟踪 `kalloc_ext` 和 `kfree_ext`。核对内存池、请求大小、分配返回值、释放地址和释放大小。只在虚拟机中比较地址，不向日志输出。两份独立内核的结果如下。

| 链接方式 | 可用内存 | 每次启动分配 / 释放 | 每次核对字节 | 后续启动结果 |
| --- | --- | --- | ---: | --- |
| direct | 2,047 和 6,335 MiB | 14 / 14 | 82,470 | 缺少 Image4 |
| combined | 2,047 和 6,335 MiB | 14 / 14 | 82,470 | 缺少 Image4 |

累计 56 次分配和释放，核对 329,880 字节。探针不装入解析器或旧版 MiniAMFI，不改变安全策略。另对原始虚拟机内核复测四次，均停在相同的信任缓存初始化位置。

## TrustCache 的 15 个函数位置

[检查程序](../tools/probe_trust_abi.py)按成员名称逐个测量。完整使用本地旧版两个头文件时，旧 Image4 头缺少当前环境需要的 `i4if_v20`。为单独定位 AMFI 问题，可以在两次测量中都保持目标 Image4 头文件。这个选项只生成布局报告。

| TrustCache 子表内的位置（字节） | 旧版 v3 | 目标 v4 |
| --- | ---: | ---: |
| 前 9 个函数 | 8 至 72 | 8 至 72 |
| queryGetUUID | 无 | 80 |
| constructInvalid | 80 | 88 |
| checkRuntimeForUUID | 88 | 96 |
| extractModule | 96 | 104 |
| getModule | 104 | 112 |
| getUUID | 112 | 120 |
| 子表总长 | 120 | 128 |

[目标头文件](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/libkern/libkern/amfi/amfi.h#L226-L250)在中间增加一个方法。XNU 10063.121.3、11417.140.69 与小米 10 旧版 AMFI 头都测到 v3，12377.121.6 为 v4。外层 AMFI 版本相同也未必兼容。仅更改版本号会让[目标 UUID 查询调用](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/bsd/kern/kern_trustcache.c#L771-L788)找到错误的函数。

[编译期检查](../kernel/umi26_trust_abi.h)覆盖全部 15 个偏移。14 个已有方法和外部声明核对类型，新增方法单独核对查询令牌与 16 字节 UUID 的预期类型。仍需匹配目标接口、能真实验证签名的服务实现。没有调用旧表，也没有把缺失方法当成成功。

## 复测

沿用[虚拟机信任诊断](ram-trust.md#复现)的可信构建和变量，OLD_XNU 指向旧参考工程本地构建的 xnu 目录，OLD_SOURCE 指向对应的 miniamfi_entitlements.cpp 源文件。所有编译输出都在临时目录，原来的构建报告保持不变。

```sh
python3 "$REPO/tools/probe_umi_heap.py" "$LAB/release" "$D/report" \
  --ld "$LD64" --nm "$NM" --loader "$REPO/out/umi26-xnu-probe/loader.efi" \
  --parser "$OLD_SOURCE" \
  --original "$OLD_XNU/BUILD/obj/DEVELOPMENT_ARM64_BCM2837/libkern/DEVELOPMENT/miniamfi_entitlements.cpo"

python3 "$REPO/tools/probe_trust_abi.py" "$LAB/release" \
  --compare "$OLD_XNU/libkern" --amfi-only
```

首条命令可同时省略 parser 和 original 两个参数，单独复测四次内存实验。输出四次 PASS 后的退出码 3 表示仍缺服务。第二条命令退出码 3 表示布局不兼容。均无需连接手机。
