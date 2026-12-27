# 小米 10 的 ARM64 内核组件测试

目标是让小米 10 启动器生成的数据，能由 XNU 的设备树和启动参数代码正确读取。程序在电脑上模拟 ARM64 指令，既不访问手机，也没有存储驱动。输出的 `umi26-test.macho` 只能用作组件测试，不能交给手机启动器。

## 本次编译到哪一步

使用 Apple 公开的 [xnu-12377.121.6](https://github.com/apple-oss-distributions/xnu/tree/ac9718fb1af618d5ce8678d0dc6e8a58f252216f) 中的 [device_tree.c](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/pexpert/gen/device_tree.c)、[bootargs.c](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/pexpert/gen/bootargs.c) 和 [pe_bootargs.c](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/pexpert/arm/pe_bootargs.c)。三个文件连同原版 ARM64 启动参数和设备树头文件在临时目录内编译。工具按统一换行后的 SHA-256 检查输入，不修改上游源码。

- [测试输入](../tests/xnu26/fixture.c)复用打过补丁的 UMI 启动器中的参数赋值、主板属性、CPU 和 GIC 节点生成代码。内存窗口、面板信息和计时器读数是测试样本。
- [接收端检查](../kernel/umi26_early.c)使用 XNU 的设备树查找和命令行解析函数，以及参考工程的内置主板表。它核对机型、内存边界、显示范围、单核设置、中断控制器地址与时钟频率。只检查声明值，未操作硬件寄存器。
- [测试环境](../tests/xnu26/)只提供必要的类型、内存与字符串操作、简化的 PE 状态和入口。未使用的内核分配器和固件查询如果被调用会停止测试。没有初始化整个 XNU、虚拟内存、线程调度、硬件中断或用户空间。

单核模式用物理核心 7 作为逻辑 CPU 0，标识为 `0x700`。参考启动器见到任意 `cpus=` 就可能继续枚举其他核心。现在只有受监督的单核测试路径会跳过这一步，避免把控制菜单的核心交给测试内核。

## 在电脑上复现

使用 [U 与 D 的固定版本](porting.md)、上述 Apple 版本、Linux 或 WSL、Python 3.10 以上、GNU patch、Clang 与 ld64.lld。下面的 ARM64 编译已用 LLVM 18 验证。运行模拟器还需要 Python 包 `unicorn`，实测版本为 2.1.4。构建与运行可以放在不同主机上，使用同一个本地输出目录。

```sh
python3 tools/build_xnu_probe.py --umi ../umi --darwin ../darwin --xnu ../xnu-12377.121.6
python3 tools/run_xnu_probe.py
```

第一个命令在 `out/xnu26-probe/` 生成 ARM64 目标文件和本地测试程序。第二个命令为每组输入重新建立模拟环境。通过条件是正常行宽、带填充行宽都通过，另外 17 组异常数据均返回预期的错误码。测试覆盖旧启动参数、缺失或冲突的机型名称、错误的 PSCI 调用方式、内存不一致、显示越界、CPU 编号、核心数量、时钟和 GIC 区域。这里的执行入口是测试函数，无法根据结果判断 iOS 能否启动。

如本地已有匹配的原厂 Android v2 格式 boot.img，可用以下命令独立核对硬件。需要 `fdtget`，不要求连接手机。

```sh
python3 tools/check_umi_boot.py /path/to/boot.img
```

参考包中的三份 Kona 设备树均给出 8 个 CPU、编号间隔 0x100、PSCI 通过 SMC 调用，GICv3 的两个基址为 0x17a00000、0x17a60000，计时器为 19.2 MHz。另一个只有元数据的条目不计入硬件数量。原厂设备树不代表真机引导时一定使用了这些值，也不能解释菜单实际计时偏差。

## 完整内核还缺什么

独立尝试编译 Apple 原始内核时，其构建系统没有原生的 UMI 机型定义。在实验环境显式给出 UMI 构建参数后，流程进入主机配置工具构建，随后因 Linux 环境缺少 Apple 的 `/usr/bin/codesign` 停止。现有的旧工程 SDK 和主机工具尚未验证能完成这一版 XNU 的完整构建。

仍须在合适的构建环境下接入真正的 UMI 板级配置、早期内存管理、CPU 启动、中断和定时器驱动，把只读检查接到内核初始化流程，再验证启动日志与失败返回。这里没有使用修改系统信任策略的补丁，也不包含 Apple 的系统文件。
