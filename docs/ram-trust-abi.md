# 小米 10 的 Image4 与 AMFI 接口兼容性

**AMFI 版本号相同，信任缓存里的函数也可能排在不同位置。** 早期诊断看了表头和前四项，可能将旧表显示为 present。现在只在 TrustCache 版本匹配本次构建时检查五个入口。其他版本显示 check ABI。这个变化限于诊断，不修改 XNU 的验签规则。

## 实测结果

用 UMI 的 kern_trustcache 编译配置，固定 ARM64 目标、编译器和其余依赖。每次只替换两份公开头文件，分别是 libkern/amfi/amfi.h 和 libkern/img4/interface.h。下表反映这些组合放进本项目后的结果，不能代表其他设备本身的编译配置。

| Apple XNU 版本 | Image4 / AMFI / TrustCache | AMFI 表字节数 | TrustCache 表字节数 | checkRuntimeForUUID 在子表内的字节偏移 |
| --- | --- | ---: | ---: | ---: |
| [12377.121.6](https://github.com/apple-oss-distributions/xnu/blob/xnu-12377.121.6/libkern/libkern/amfi/amfi.h#L231-L250) | 20 / 7 / 4 | 528 | 128 | 96 |
| [11417.140.69](https://github.com/apple-oss-distributions/xnu/blob/xnu-11417.140.69/libkern/libkern/amfi/amfi.h) | 20 / 7 / 3 | 472 | 120 | 88 |
| [10063.121.3](https://github.com/apple-oss-distributions/xnu/blob/xnu-10063.121.3/libkern/libkern/amfi/amfi.h) | 20 / 6 / 3 | 472 | 120 | 88 |
| [8796.121.2](https://github.com/apple-oss-distributions/xnu/blob/xnu-8796.121.2/libkern/libkern/img4/interface.h) | 18 / 6 / 3 | 编译不通过 | — | — |

前三组的 Image4 默认运行环境都在偏移 400，AMFI 里的 TrustCache 都在偏移 280。子表前四个入口的位置也相同。新版增加了 queryGetUUID，之后的成员位置发生变化。[当前 XNU 的 UUID 查询路径](https://github.com/apple-oss-distributions/xnu/blob/xnu-12377.121.6/bsd/kern/kern_trustcache.c#L771-L819)会用到其中一个成员。四次 QEMU virt 启动仍在信任缓存初始化前停止，尚未执行到这个查询。

最早一组的 Image4 接口没有当前环境依赖的 i4if_v20 字段。项目中单独使用的五份旧 TrustCache 兼容头文件仍可配合目标版 Image4 编译。[编译检查](../kernel/umi26_trust_abi.h)比对了其中的 14 个函数声明与目标 AMFI 表的类型。旧 API 没有独立的 queryGetUUID 声明，无法用它核对此项签名。两套诊断对象都只引用 img4if 和 amfi。

## 对照其他项目

通过 GitHub 文件对象标识核对，[小米 10S](https://github.com/printlndarling/hakios-thyme/blob/4ab639c25cf8a2ecca0f45387046367cdcb5af96/kernel/xnu/files/libkern/amfi/miniamfi.c)、[小米 15](https://github.com/superboyyy/hakios-arm64e-dada/blob/f1ae906fcc43ba8f763663257724ba938fb820ab/base/xnu/files/libkern/amfi/miniamfi.c)、[ios-hyper](https://github.com/melvincarroz/ios-hyper/blob/a9bc31ce89f42531be228368ac6783f954f3d429/security/amfi/miniamfi.c) 和 [HakiOS common](https://github.com/oosexgang/hakios-xnu-kernel/blob/af2c28996adea7dabcc63fe323a8170e1e8b9dd3/security/amfi/miniamfi.c) 这四个快照的 miniamfi.c 内容完全相同。仅凭该文件无法确认各项目最终使用的头文件、系统配置或真实验签结果。未把它加入本项目。

## 复查

沿用[信任缓存诊断](ram-trust.md)的本地工具链和 UMI 构建目录。使用可信的本地 XNU 源码，OTHER_XNU 指向待比较版本的源码根目录。比较时只复制两个头文件到临时目录，不链接或运行对方的代码。

```sh
python3 "$REPO/tools/probe_trust_abi.py" "$LAB/release"
python3 "$REPO/tools/probe_trust_abi.py" "$LAB/release" --compare "$OTHER_XNU/libkern"
```

第一条命令打印本地版本、大小和偏移。第二条命令返回 0 表示所查字段一致且编译检查通过，3 表示发现布局或版本差异，1 表示无法完成检查。任何一项都不能证明已注册服务或已完成签名验证。
