# 小米 10 内核随机数注册实验

**QEMU virt 上的 XNU 已通过原来停住的内存管理初始化步骤。** 这轮实验时手机只验证过第五版核心 7 自检。这次没有给手机发送内核、重启或写入分区。

## 为什么启动时有随机数据，内核还会停下

启动器的 256 字节随机数据供启动早期使用。稍后，[内存管理模块](https://github.com/apple-oss-distributions/xnu/blob/xnu-12377.121.6/osfmk/vm/vm_map_store.c#L711-L725)需要通过已注册的服务为每颗 CPU 初始化自己的随机状态。原来的独立内核没有加载这个服务，第一次请求时函数表为空。

[小米 10](https://github.com/JopangJovan/hackios-xnu-kernel-umi/blob/30cc789da2fab3bce00bdcc8b9d016ae9df4f9d7/xnu/files/osfmk/minicrypto/mc_provider.c#L450-L470)、[小米 10S](https://github.com/printlndarling/hakios-thyme/blob/a667e598565976b555c731b045f7ee063ac15221/kernel/xnu/files/osfmk/minicrypto/mc_provider.c)和 [HakiOS common](https://github.com/oosexgang/hakios-xnu-kernel/blob/af2c28996adea7dabcc63fe323a8170e1e8b9dd3/crypto/mc_provider.c#L847-L875)都在 EARLY_BOOT 的 FIRST 顺序注册服务，再初始化内核随机数生成器。内存管理的调用排在 MIDDLE。三者有共同的代码来源，不能当成三次独立的实机证明。

本项目选用 common 版本。构建时从本地目录核对五个文件的 SHA-256，只在临时目录内用 UMI 的 OSFMK 配置编译四个对象，保留上游自检。两种配置各链接 1,017 个对象。完整扩展接口检查仍缺 67 项。上游说明[列出了不支持的功能](https://github.com/oosexgang/hakios-xnu-kernel/blob/af2c28996adea7dabcc63fe323a8170e1e8b9dd3/crypto/mc_provider.c#L1-L22)，包括 RSA 和部分加密模式。这里只用于无磁盘实验，不能据此认定系统验签、加密卷或用户数据保护可用。

## 实际验证

[启动探针](../tools/probe_umi_rng.py)观察函数入口、返回值、调用长度和注册状态，不读取种子、生成器内部状态或输出缓冲区。每组使用 2047 和 6335 MiB 两种模拟内存大小，各跑直接链接和合并后链接两种内核。

| 环境 | 结果 |
| --- | --- |
| 不含服务的 QEMU virt 基线 | 4 组均在首次请求之前读到空服务表，按预期停止 |
| 接入服务的 QEMU virt | 4 组三项上游自检都成功。服务表注册返回成功，PRNG 就绪。内存管理实际调用 read_random，生成请求长度一致，初始化函数正常返回 |
| 接入服务的小米 10 地址配置 | 4 组均完成页表切换并返回。此模型没有骁龙 GIC，测试仍在访问中断硬件前停止 |

进度 6 表示随机数服务就绪。探针还确认了 XNU 接收心跳任务的调用返回。进度 7 才代表第一次定时回调发生，当前只有独立的模拟时钟测试到达这一阶段。

第一次探索执行时，XNU 在信任缓存初始化报告缺少 Image4 接口。后续[双服务诊断](ram-trust.md)在[当前配置的信任缓存初始化函数](https://github.com/apple-oss-distributions/xnu/blob/xnu-12377.121.6/bsd/kern/kern_trustcache.c#L564-L602)入口停下，确认 Image4 和 AMFI 都未注册。没有改动信任校验，也没有进入用户空间。加入诊断后需重新编译平台对象，链接输入增至 1,018 个。

## 在本地复查

沿用[中断测试](ram-irq.md)的环境和两套对象目录。PLATFORM 指向带有 `--virt-irq` 的对象目录，COMMON 指向 [common 固定版本](https://github.com/oosexgang/hakios-xnu-kernel/tree/af2c28996adea7dabcc63fe323a8170e1e8b9dd3/crypto)的本地源码根目录。需要先按上游说明准备源码。构建脚本不下载依赖。

```sh
cd "$LAB"
D=$(mktemp -d "$LAB/rng-virt.XXXXXXXX")
python3 "$REPO/tools/link_umi_core.py" mm-final/input.list "$TOUCH" "$RUNTIME" "$D/report" \
    --touch --ram-platform "$PLATFORM" --ld "$LD64" --nm "$NM" --baseline "$BASELINE" \
    --common-crypto "$COMMON/crypto"
```

完整扩展检查仍返回 3。核对两份独立链接均成功后，再运行以下命令。

```sh
python3 "$REPO/tools/probe_ram_mmu.py" "$D/report/standalone" --nm "$NM" \
    --loader "$REPO/out/umi26-xnu-probe/loader.efi" --virt-irq --check-rng
cd "$REPO"
python3 -m unittest discover -s tests
```

要复查 UMI 地址配置，请在另一个目录使用不带 `--virt-irq` 构建的对象，保留链接选项 `--common-crypto`。运行探针时同时去掉 `--virt-irq` 和 `--check-rng`。发布内容限于适配代码、测试与说明。第三方实现、内核、镜像和日志均留在本地。
