# 小米 10 信任缓存运行时内存实验

**为 AMFI 保留了 64 字节可写空间。** 这块内存用来存放运行时状态。外部信任缓存文件、Image4 和 AMFI 服务仍未提供，未执行签名验证。手机未重启。

## 参考依据与适用范围

[UniXNU 的 iPadOS 26.5.2 配置](https://github.com/UniXNU/UniXNU/blob/71222d64edd2abc26488368adf49898a08c5b0ed/profiles/os/ipados-26.5.2-23F84/profile.toml)也使用 XNU 12377.121.6。它通过预链接接入原始 AppleImage4 和 AppleMobileFileIntegrity 组件。[arm64e 补丁清单](https://github.com/UniXNU/UniXNU/blob/71222d64edd2abc26488368adf49898a08c5b0ed/profiles/arch/arm64e/patches/xnu/series)包含[运行时内存调整](https://github.com/UniXNU/UniXNU/blob/71222d64edd2abc26488368adf49898a08c5b0ed/patches/xnu-12377/trustcache-runtime-layout.patch)。上游指出，新版 AMFI 会在可变状态内维护两份列表，而旧头文件只声明了一份。

本实验的 UMI 目标为 ARM64，内核没有外部扩展。UniXNU 的 arm64e 配置有[额外硬件要求](https://unixnu.com/zh/porting/arm64e)。[UniXNU 小米 10 的真机记录](https://unixnu.com/zh/devices/umi)使用 iPadOS 17.7.11。不能据此推断本机能够加载 iOS 26.6.2 的原始组件。

## 改动与复查

UMI 编译器测得旧的 TrustCacheMutableRuntime_t 为 8 字节。本地仅在临时目录改写已核对版本的 XNU 源文件，把非监控分支的可变状态放入[独立的对齐存储区](../kernel/umi26_trust_storage.h)。保留原类型和起始地址关系，预留容量为 64 字节，按 64 字节对齐。这个容量参考上游实验，尚未得到目标版服务的实际内存需求确认。

按[诊断步骤](ram-trust.md)在新目录重编译。平台构建需要原 Linux 构建目录中的 `deps/hostinc/xnu_clang_compat.h` 和 llvm-objcopy。脚本检查源码和兼容头文件摘要，在本地比较原始与新编译的 kern_trustcache.o 的 `__TEXT,__text`。本次两种配置的 3,496 字节指令均与原对象一致。检查范围是重定位前的指令，不包括链接后的地址和数据。原始源码树保持不变。

| 检查阶段 | 结果 |
| --- | --- |
| 4 组 UMI 地址配置 | 切换页表后，预留区在可写数据段，地址对齐、指针正确、64 字节全零，停在中断控制器访问前 |
| 4 组 QEMU virt 配置 | 同样检查通过，在信任缓存初始化入口再次检查，仍全零。Image4 和 AMFI 均未注册 |
| 4 组旧版随机数测试 | 继续运行至原来的停止点，不对旧内核宣称完成新存储检查 |

`--check-trust` 需要新版平台对象。诊断成功后仍以 BLOCKED 和返回码 3 表示缺少服务。完整扩展接口构建仍缺 67 个导出符号。

## 设备树位置

本实验曾将模拟设备树移到内核前方，切换页表后未到达下一个检查点，已撤回。[XNU 的映射代码](https://github.com/apple-oss-distributions/xnu/blob/xnu-12377.121.6/osfmk/arm64/arm_vm_init.c#L1598-L1606)将本配置未锁定的设备树按内核末尾之后的区域重新映射。当前保留设备树原位置，检查其虚拟地址、长度和根节点名称。

[外部信任缓存有独立的位置要求](https://github.com/apple-oss-distributions/xnu/blob/xnu-12377.121.6/osfmk/arm64/arm_vm_init.c#L1307-L1362)。当前版本没有声明外部缓存，模拟器核对了内核记录的缓存起点和长度均为零。内核前的空闲空间没有被分配为缓存。后续仍需验证来源、版本、内存边界和实际装载，不能用空缓存代替。
