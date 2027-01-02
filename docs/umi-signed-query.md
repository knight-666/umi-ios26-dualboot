# 在 XNU 虚拟机验证测试签名、设备树交接和 TrustCache v4 调用

**用自编样本走完了 15 个 v4 接口的实验调用。** 8 次样本一致的启动都能在实验内查到记录。另 8 次在开机前改动了设备树里程序摘要的一位，全部拒绝，按摘要和编号都查不到记录。 这项实验没有加载苹果的 Image4 和 AMFI 服务。正常启动仍停在进入 BSD 之前。

## 实际验证对象

[UniXNU 的完整性说明](https://unixnu.com/zh/concepts/security)把系统安全组件和[引导时提供的输入](https://unixnu.com/zh/concepts/payload)分开。它保留原始组件。本地实验没有拿到适用于本机配置的同类组件，因此把签名验证、查询和真实服务注册分开验收。

- [XNU 12377.121.6 的 AMFI 头文件](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/libkern/libkern/amfi/amfi.h#L137-L250)规定了 v4 函数接口。[TrustCache 原始结构](https://github.com/apple-oss-distributions/xnu/blob/xnu-8796.121.2/EXTERNAL_HEADERS/TrustCache/RawTypes.h)另有版本号。本实验采用 v2 条目的字段布局。
- [电脑端工具](../tools/probe_umi_signed.py)只读取[已固定摘要的合成 APFS 盘](umi-init-read.md)内自编的 `/sbin/umi-init`。它复核程序的 13 个代码页，生成一条带实验标识的 128 字节记录，包含程序与 CodeDirectory 的完整 SHA-256、随机 UUID、20 字节查询键及属性。查询键取自 CodeDirectory 的 SHA-256 前 20 字节。
- 每轮构建用 Python cryptography 生成一次性 Ed25519 密钥并签署这条记录。私钥仅在电脑端内存中使用，不导出。公钥、测试记录、签名和程序字节作为数据编入临时诊断镜像，未改动原程序或其本地签名。公钥与样本来自同一测试环境，因此无法证明外部发布者身份。
- [虚拟机测试单元](../tests/umi_signed_query.c)在 EARLY_BOOT 中使用独立的 [Monocypher Ed25519 实现](https://monocypher.org/manual/ed25519)验签。随后核对记录格式，通过 XNU 的 SHA-256 函数重新计算 CodeDirectory、13 个代码页和全文件摘要。程序只作为数据读取，不执行。
- 只有通过验签、文件核对和设备树数据比对的记录才允许在本次测试中查询。查询使用测试专用对象，类型标记为无效，不挂到系统信任缓存。程序没有构造或注册 AMFI 服务表，没有改变系统策略。实验签名不能替代苹果的 Image4 清单、证书链和设备绑定检查。

## 15 个接口分别测了什么

编译时用目标头文件检查以下函数的参数和返回类型，运行时用 QEMU 执行断点核对其调用顺序。这些函数是隔离的实验实现，只测了单条记录和一种查询范围。接口数量表示测试范围，不能用来估算系统移植完成度。

| 实验功能 | 已验证的 v4 接口 |
| --- | --- |
| 实验数据包验签，核对设备树交来的原始模块 | `load`、`loadModule` |
| 用代码目录摘要查询，读取命中记录的 UUID | `query`、`queryGetUUID` |
| 按 UUID 反查缓存对象并读回标识 | `checkRuntimeForUUID`、`getUUID` |
| 读取命中项的哈希类型、标志、约束类别和支持的字段 | `queryGetHashType`、`queryGetFlags`、`queryGetConstraintCategory`、`queryGetCapabilities` |
| 从实验包中取出模块，创建标记为无效的对象 | `extractModule`、`constructInvalid` |
| 读回原始数据、长度和模块支持的字段 | `getModule`、`getCapabilities` |
| 读取命中对象的缓存类型，确认仍为无效 | `queryGetTCType` |

`queryGetUUID` 和旧有的 `getUUID` 分别接收查询凭据和缓存对象。两条路径必须返回相同的 UUID。实验还验证了验签前不可查、重复提交不可覆盖、错误摘要和错误 UUID 不命中、无效及过期的查询凭据被拒绝。

## 两个加载接口和设备树交接

在苹果公开的 XNU 中，[动态加载路径](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/bsd/kern/kern_trustcache.c#L560-L676)把数据包和清单传给 `load`。[静态启动路径](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/bsd/kern/kern_trustcache.c#L1070-L1289)从设备树读取地址和长度，按偏移表找到模块，传给 `loadModule`。[UniXNU 的启动说明](https://unixnu.com/zh/concepts/security)也把设备树交接和原始组件的验证职责分开。

[实验代码](../tests/umi_lab_load.h)特意让两条路径核对同一份数据，便于发现交接时的改动。这个先后顺序只用于测试。函数只接收本次实验的私有对象和无效缓存类型。两者均未接入 AMFI。

1. [虚拟机设备树](../tools/ram_guest_tree.py)在 `/chosen/memory-map` 下增加两个实验字段。`UMI-Lab-Range` 存放物理地址和长度，`UMI-Lab-Bytes` 内嵌 8 字节数量与偏移表、48 字节模块。只有显式传入实验模块的 QEMU virt 测试才生成这两个字段。系统的 `TrustCache` 属性保持缺失。
2. 内核用 SecureDT 读取两个字段，用 `ml_vtophys` 核对首尾物理地址，再核对数量和偏移。测试分别改变地址和长度，两次都被拒绝。全程只读取已定位的属性内容。
3. `load` 接收 75 字节的实验数据包和 192 字节的自定义凭据。凭据由 128 字节记录和 64 字节 Ed25519 签名组成。内核核对包内模块、签名、程序及页面摘要。测试清空输入后，再确认保留的副本仍然正确。
4. `loadModule` 把设备树模块与验签记录逐字节比较，两者一致才开放实验查询。第二组启动只在电脑端改动设备树副本的一个字节，保留原始签名记录。验签成功后，模块比对失败，查询仍然关闭。

每次样本一致的启动，电脑通过 QEMU 断点核对下面 12 次调用的参数和返回值。静态、工程和可加载三类系统缓存的计数都保持为零。

| 实验接口 | 成功 1 次 | 拒绝 5 次 |
| --- | --- | --- |
| `load` | 数据包和凭据相符，验签及文件核对通过 | 系统静态类型、凭据过短、数据包改动、签名改动、重复提交 |
| `loadModule` | 原始模块与已验签记录相符 | 验签前提交、系统静态类型、长度不足、摘要改动、重复提交 |

## 能读出内容，还要核对签名记录

[苹果公开的旧版接口说明](https://github.com/apple-oss-distributions/xnu/blob/xnu-8796.121.2/EXTERNAL_HEADERS/TrustCache/API.h#L74-L113)将模块提取和签名验证分开。本次参照 [PyIMG4 的容器结构](https://github.com/m1stadev/PyIMG4/blob/master/pyimg4/parser.py)，只给[实验解析器](../tests/umi_im4p.h)提供固定的 75 字节 IM4P 样本。它使用实验类型 `umil`、说明 `UMI26 LAB` 和 48 字节的模块。仅支持短格式 DER 长度，不处理加密、压缩或 IM4M 签名清单。

- 截断、多余字节、7 处容器字段错误和 5 处模块字段错误，合计 14 种输入均被拒绝。解析失败会清空上一次成功留下的结果。
- 单独改动程序摘要 CDHash 的一位，包仍能解析。将模块与已验签记录的末尾 48 字节逐字节比较，改动版不匹配，原版匹配。实验签名覆盖的是 128 字节记录，未签署整个 IM4P 包。
- 即使匹配，实验对象的类型仍为 `kTCTypeInvalid`。系统不会因这次对比而信任它。

## XNU 在哪一步拒绝加载

直接调用 [XNU 的 `load_trust_cache_with_type`](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/bsd/kern/kern_trustcache.c#L893-L984)，分别传入该入口排除的静态、工程、旧版和无效类型。清单位置只传入测试标记。每次样本一致的启动都观测到 4 次 `KERN_INVALID_ARGUMENT`，共 32 次。没有进入下层 `_xnu_load_trust_cache`，静态和工程缓存计数保持为零。这里验证了类型检查，未执行苹果验签，没有调用系统的 v4 服务。

## 七种测试记录的拒绝结果

| 错误输入 | 观察到的拒绝阶段 |
| --- | --- |
| 签名改动一位、另一把密钥签名、签名后改动 UUID | Ed25519 验签 |
| 保留字段为非零，但使用正确测试密钥签名 | 记录格式检查 |
| 更改 CodeDirectory | 目录摘要检查 |
| 更改程序偏移 16,384 的一个字节 | 代码页检查 |
| 更改签名区头部，保持目录和代码页原样 | 全文件摘要检查 |

每轮以 direct、combined 两种方式链接，分别使用 2,047 MiB 和 6,335 MiB 虚拟内存。每种组合各用原始和改动后的设备树启动一次。换新密钥重新构建并重复，合计 16 次。每次走到真实信任缓存初始化时都再次核对 Image4、AMFI 和 CoreEntitlements 的登记位置。三者仍为空，随后捕获已知的 Image4 缺失错误并停止。另行复测了四次[原始启动](umi-bsd-boot.md)，均未进入 `bsd_init`。

## 如何复测

准备可信的[虚拟机构建报告](umi-bsd-boot.md#本地复测)和[本地合成盘](umi-init-read.md#如何复测)。本次使用 Python cryptography 41.0.7、pyasn1 0.4.8 和 [Monocypher 4.0.3 官方源码包](https://monocypher.org/download/)。将 MONOCYPHER 指向原始 tar.gz 文件。工具核对发布包的 SHA-512 后只读取所需的四份源码和头文件。无需向仓库提交第三方源码、签名或镜像。

```sh
python3 "$REPO/tools/probe_umi_signed.py" "$LAB/release" "$D/report" \
  "$UMI26_TEST_APFS_INIT" "$MONOCYPHER" --ld "$LD64" --nm "$NM" \
  --loader "$REPO/out/umi26-xnu-probe/loader.efi"
```

一次运行应输出八行 PASS，随后返回 3 表示正常启动依然受阻。设置 `UMI26_SIGNED_DISK` 为同一合成盘路径还可以启用[电脑端独立样本测试](../tests/test_umi_signed.py)，其中使用 `openssl asn1parse` 另行检查 DER 结构。本工具不连接手机。后续接入真实提供方时，需要重新验证注册时序、可溯源的签名样本和拒绝路径，不能把本实验的结果计入系统认证。
