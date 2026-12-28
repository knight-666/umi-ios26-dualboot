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

第一个命令在 `out/xnu26-probe/` 生成 ARM64 目标文件和本地测试程序。第二个命令为每组输入重新建立模拟环境。52 组测试中 6 组合法样本通过，46 组异常样本均返回预期错误码。测试覆盖机型、PSCI、显示、CPU、计时器、GIC、[外设窗口](common26.md)、内存布局和[平台输入检查](ram-platform.md)。

## 启动器如何交出设备树

[小米 10 启动器](https://github.com/EndermanV/hackios-xnu-kernel-umi/blob/eeb043a4fc41fd995aa87db2543250cc0dbde613/devices/xiaomi-mi-10/loader/loader.c#L3251-L3255)给设备树留出 64 KiB，后面是 16 KiB 启动参数页，然后才是空闲内存。[写入参数的地址](https://github.com/EndermanV/hackios-xnu-kernel-umi/blob/eeb043a4fc41fd995aa87db2543250cc0dbde613/devices/xiaomi-mi-10/loader/loader.c#L3793-L3796)是虚拟地址。此前的模拟样本直接提供测试数组的地址，无法发现地址换算错误。

现在[两端共用的检查](../kernel/umi26_layout.h)根据第一处空闲物理地址反推设备树的位置，核对 32 MiB 内存窗口对齐、16 KiB 页、1 MiB 日志保留区、地址溢出、显示与加载区重叠。规则仅适用于本项目固定版本的 RAM 启动器。启动器在交接前拦截不一致的布局。内核侧的检查仍在 SecureDTInit 之后记录结果，不提供故障恢复。

测试使用启动器的地址赋值语句。模拟器另向设备树解析器提供有效的本地数据，避免用故意填错的地址访问内存。两种构建都运行本项目的 `umi26_board.c`。没有建立真实页表，也没有确认真机的可用内存区域。

## 用内核构建目录复核

可选步骤需要[首次构建](xnu-native.md)保留的 UMI 目录和 LLVM 20。将 LLVM 20 的工具放入 PATH，`TREE` 指向包含 `BUILD/obj` 的本地 XNU 工作树。板级编译只提取两份本机编译记录里的宏定义和取消定义，使用生成的内核头文件与 Clang 内置头文件。不会执行记录中的命令。其他测试组件仍使用独立测试环境。

```sh
python3 tools/build_xnu_probe.py --umi ../umi --darwin ../darwin --xnu ../xnu-12377.121.6 --kernel-headers "$TREE"
python3 tools/run_xnu_probe.py --kernel-headers
```

本次两种构建均通过相同的 52 组测试。第二种构建分别检查了启动检查代码的 208 个编译输入和板级代码的 207 个编译输入，未发现 SDK 路径。该结果只涉及这两个编译单元。测试环境的栈检查失败会终止模拟执行。两种输出分目录保存，不能用于 Fastboot。

如本地已有匹配的原厂 Android v2 格式 boot.img，可用以下命令独立核对硬件。需要 `fdtget`，不要求连接手机。

```sh
python3 tools/check_umi_boot.py /path/to/boot.img
```

参考包中的三份 Kona 设备树均给出 8 个 CPU、编号间隔 0x100、PSCI 通过 SMC 调用，GICv3 的两个基址为 0x17a00000、0x17a60000，计时器为 19.2 MHz。另一个只有元数据的条目不计入硬件数量。原厂设备树不代表真机引导时一定使用了这些值，也不能解释菜单实际计时偏差。

## 完整内核还缺什么

新版[内核构建记录](xnu-native.md)已验证独立的 UMI 机型配置和六个 Linux 主机工具的本地签名。设备表和启动检查已进入 XNU 的平台初始化代码，尚未在真机执行。

仍须完成内存管理和板级支持、补齐 DriverKit 接口实现，再验证 CPU 启动、中断、定时器、启动日志与失败返回。这里没有使用修改系统信任策略的补丁，也不包含 Apple 的系统文件。
