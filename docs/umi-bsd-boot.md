# 小米 10 实验内核在正常 BSD 启动前停在哪里

**四次独立虚拟机启动都停在 XNU 报告 Image4 接口缺失的位置。** 还没进入 `bsd_init`。AMFI 在三个检查点也都没有注册。当前构建会先检查 Image4，所以不能把这一处停机算成 AMFI 的运行测试。

## 这次怎么确认

使用 XNU 12377.121.6 的独立 ARM64 虚拟机构建，不加载外部扩展或系统盘。[先前测试](ram-trust.md)在信任缓存初始化的第一条指令前停止。[新的启动观察程序](../tools/probe_bsd_boot.py)从 EFI 交接开始监视正常启动函数，让内核自己执行信任缓存初始化。QEMU 的执行断点在第一条 `panic` 指令前停住虚拟机，随后立即销毁。没有修改内核指令、接口表或注册状态。

| 构建 | 可用内存 | 信任缓存初始化 | 首个停机位置 | 进入 BSD |
| --- | --- | --- | --- | --- |
| direct | 2,047 MiB、6,335 MiB 各一次 | 已进入 | Image4 缺失 | 否 |
| combined | 2,047 MiB、6,335 MiB 各一次 | 已进入 | Image4 缺失 | 否 |

- 持续观察初始化、两个服务注册入口、静态信任缓存加载、锁定、BSD、根设备查找、挂载和首个用户任务等函数。意外顺序、重复进入、注册状态改变或新进入后续阶段都会终止当前诊断，避免套用旧结果。
- 在早期诊断、信任缓存初始化和停机入口分别查看 Image4 和 AMFI 注册槽是否为空。停机时检查返回地址指向的调用点属于 `trust_cache_runtime_init`，并核对消息参数指向本地镜像内唯一的已知错误文本。没有输出地址、寄存器或内存内容。
- 三个检查点都看到两个空槽。与[当前分支的检查顺序](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/bsd/kern/kern_trustcache.c#L582-L598)一致。没有执行签名验证，也没有证明补齐两项服务后就能启动。

## 区分两次进程数据分配

四次都在 `kernel_bootstrap` 和 `kernel_bootstrap_thread` 之间依次观察到 `task_init`、`task_create_internal` 和 `proc_ro_alloc`。最后这个函数虽然带有进程的名字，但当时的前两个进程参数都为空，第三个参数对应 `kernel_task`。这次只分配了[内核任务的只读数据](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/osfmk/kern/task.c#L1633-L1638)。

[正常 BSD 初始化](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/bsd/kern/bsd_init.c#L518-L560)建立凭据后，还需要带 `kernproc` 和进程数据再次调用分配函数。仅看到第一次分配，无法认定进程环境已经就绪。[根挂载实验](umi-bsd-root.md)另行准备了相关组件，只能验证指定测试卷上的路径查找。那份内核会被本观察程序拒绝。

## 与参考项目对照

[小米 10 标准版的运行记录](https://github.com/EndermanV/hackios-xnu-kernel-umi/blob/eeb043a4fc41fd995aa87db2543250cc0dbde613/devices/xiaomi-mi-10/uefi/README.md#L28-L39)分别记录了内存盘和静态初始进程。[小米 10S 的根挂载回调](https://github.com/printlndarling/hakios-thyme/blob/c7364b09cd5414f0da9297d5c46e6a0ccfd910c7/kernel/xnu/files/bsd/miscfs/apfs/apfs_vfsops.c#L1204-L1236)依赖系统传入的挂载点与设备节点。[小米 10 至尊版的运行日志](https://github.com/ClEirayiya/MI10U-ios26/blob/d7ed7c3eb49ef293559cb31c5b78ede7ccd3a3a0f90537cc04be37140a5fc582/logs/cas-rd12-kernel.txt#L1025-L1067)还能看到根卷信息和用户进程的输出。后续要分别取得这些阶段在本机上的证据。

1. 首先需要能实际提供验证能力的服务。按[启动线程顺序](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/osfmk/kern/startup.c#L865-L922)验证信任缓存初始化和静态缓存加载完成，随后观察机器与 IOKit 锁定以及 `bsd_init` 入口。
2. 再检查正常进程凭据、文件描述符、缓冲区和 VFS 初始化。确认[根设备选择、根挂载与目录交接](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/bsd/kern/bsd_init.c#L885-L954)完成，并按系统要求完成卷认证。
3. 最后检查[首个用户任务及程序装载](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/bsd/kern/bsd_init.c#L1047-L1110)。仅进入函数不能证明装载成功。

## 本地复测

沿用[虚拟机信任诊断构建](ram-trust.md#复现)，使用带[信任缓存运行时存储](ram-trust-storage.md)的 `--virt-irq` 配置。以下变量与前文相同。在 Linux 上使用 QEMU 8.2.2 的单核 virt 机器，调试连接只用临时目录内的 Unix 套接字，无需连接手机。

```sh
python3 "$REPO/tools/probe_bsd_boot.py" "$D/report/standalone" \
    --loader "$REPO/out/umi26-xnu-probe/loader.efi" --nm "$NM"
```

四次均确认同一阻碍才会打印汇总并返回 3，表示 **BLOCKED**。文件不符、意外执行路径、超时或其他诊断失败须另行调查。接入真实提供方之后应重新核对调用顺序和观察点。
