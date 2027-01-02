# 在 XNU 虚拟机验证测试签名和 TrustCache v4 查询

**两轮共 8 次虚拟机启动都验证了自编程序的测试记录。每次接受 1 份有效样本，拒绝 7 份错误样本。** 这项实验没有加载苹果的 Image4 和 AMFI 服务。正常启动仍停在进入 BSD 之前。

## 实际验证对象

[UniXNU 的完整性说明](https://unixnu.com/zh/concepts/security)把系统安全组件和[引导时提供的输入](https://unixnu.com/zh/concepts/payload)分开。它保留原始组件。本地实验没有拿到适用于本机配置的同类组件，因此把签名验证、查询和真实服务注册分开验收。

- [XNU 12377.121.6 的 AMFI 头文件](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/libkern/libkern/amfi/amfi.h#L137-L250)规定了 v4 函数接口。[TrustCache 原始结构](https://github.com/apple-oss-distributions/xnu/blob/xnu-8796.121.2/EXTERNAL_HEADERS/TrustCache/RawTypes.h)另有版本号。本实验采用 v2 条目的字段布局。
- [电脑端工具](../tools/probe_umi_signed.py)只读取[已固定摘要的合成 APFS 盘](umi-init-read.md)内自编的 `/sbin/umi-init`。它复核程序的 13 个代码页，生成一条带实验标识的 128 字节记录，包含程序与 CodeDirectory 的完整 SHA-256、随机 UUID、20 字节查询键及属性。查询键取自 CodeDirectory 的 SHA-256 前 20 字节。
- 每轮构建用 Python cryptography 生成一次性 Ed25519 密钥并签署这条记录。私钥仅在电脑端内存中使用，不导出。公钥、测试记录、签名和程序字节作为数据编入临时诊断镜像，未改动原程序或其本地签名。公钥与样本来自同一测试环境，因此无法证明外部发布者身份。
- [虚拟机测试单元](../tests/umi_signed_query.c)在 EARLY_BOOT 中使用独立的 [Monocypher Ed25519 实现](https://monocypher.org/manual/ed25519)验签。随后核对记录格式，通过 XNU 的 SHA-256 函数重新计算 CodeDirectory、13 个代码页和全文件摘要。程序只作为数据读取，不执行。
- 只有通过全部检查的记录才允许在本次测试中查询。查询使用测试专用对象，类型标记为无效，不挂到系统信任缓存。程序没有构造或注册 AMFI 服务表，没有改变系统策略。实验签名不能替代苹果的 Image4 清单、证书链和设备绑定检查。

## 八个只读接口

编译时用目标头文件检查以下函数的参数和返回类型，运行时用 QEMU 执行断点核对其调用顺序。只验证单个固定样本和一种查询范围，未实现全部 15 个接口。

| 查询功能 | 已验证的 v4 接口 |
| --- | --- |
| 用代码目录摘要查询，读取命中记录的 UUID | `query`、`queryGetUUID` |
| 按 UUID 反查缓存对象并读回标识 | `checkRuntimeForUUID`、`getUUID` |
| 读取命中项的哈希类型、标志、约束类别和支持的字段 | `queryGetHashType`、`queryGetFlags`、`queryGetConstraintCategory`、`queryGetCapabilities` |

新增的 `queryGetUUID` 和旧有的 `getUUID` 分别接收查询凭据和缓存对象。两条路径必须返回相同的 UUID。实验还验证了验签前不可查、重复提交不可覆盖、错误摘要和错误 UUID 不命中、无效及过期的查询凭据被拒绝。

## 七种拒绝结果

| 错误输入 | 观察到的拒绝阶段 |
| --- | --- |
| 签名改动一位、另一把密钥签名、签名后改动 UUID | Ed25519 验签 |
| 保留字段为非零，但使用正确测试密钥签名 | 记录格式检查 |
| 更改 CodeDirectory | 目录摘要检查 |
| 更改程序偏移 16,384 的一个字节 | 代码页检查 |
| 更改签名区头部，保持目录和代码页原样 | 全文件摘要检查 |

每轮以 direct、combined 两种方式链接，分别使用 2,047 MiB 和 6,335 MiB 虚拟内存。换新密钥重新构建并重复，合计 8 次。每次走到真实信任缓存初始化时都再次核对 Image4、AMFI 和 CoreEntitlements 的登记位置。三者仍为空，随后捕获已知的 Image4 缺失错误并停止。另行复测了四次[内存分配](umi-heap-trust.md)和四次[原始启动](umi-bsd-boot.md)。

## 如何复测

准备可信的[虚拟机构建报告](umi-bsd-boot.md#本地复测)和[本地合成盘](umi-init-read.md#如何复测)。本次使用 Python cryptography 41.0.7 和 [Monocypher 4.0.3 官方源码包](https://monocypher.org/download/)。将 MONOCYPHER 指向原始 tar.gz 文件。工具核对发布包的 SHA-512 后只读取所需的四份源码和头文件。无需向仓库提交第三方源码、签名或镜像。

```sh
python3 "$REPO/tools/probe_umi_signed.py" "$LAB/release" "$D/report" \
  "$UMI26_TEST_APFS_INIT" "$MONOCYPHER" --ld "$LD64" --nm "$NM" \
  --loader "$REPO/out/umi26-xnu-probe/loader.efi"
```

一次运行应输出四行 PASS，随后返回 3 表示正常启动依然受阻。设置 `UMI26_SIGNED_DISK` 为同一合成盘路径还可以启用[电脑端独立样本测试](../tests/test_umi_signed.py)。本工具不连接手机。后续接入真实提供方时，需要重新验证注册时序、可溯源的签名样本和拒绝路径，不能把本实验的结果计入系统认证。
