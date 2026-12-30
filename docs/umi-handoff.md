# M11 高地址、启动参数、缓存心跳与异常退出

M11 从 [M10](umi-mmu.md) 的低地址实验推进到与 [XNU 模拟实验](ram-paired.md) 一致的 39 位地址空间和 16 KiB 页。核心 7 运行固定 ARM64 程序，核心 0 监控。只有同时验证交接、五次心跳、预期异常、下线和内存回收，才会产生 `M11-00-5`。

## 小米 10 标准版实测

**一次临时启动返回 `M11-00-5`。** 本次使用提交 [b4b41f4](https://github.com/knight-666/umi-ios26-dualboot/commit/b4b41f4d4a34291c4652b6fe39036cfbbf3d99f6) 对应的测试包。核心 7 从高虚拟地址执行程序，读取合成的启动参数和最小设备树，在指令缓存和数据缓存均开启的状态下完成五次心跳。核心 0 核对了预定读操作的异常类型、指令位置和访问地址，确认核心 7 恢复原有的 MMU 开关状态并下线，随后释放并复查内存。

从电脑发出重启请求起算，约 14.1 秒时 Fastboot 确认临时启动，27.6 秒时电脑识别到 M11 诊断接口，28.5 秒时收到回执。约 133.5 秒时同一台手机重新连接 ADB，145.6 秒时确认安卓已自动完成启动。电脑核对了设备身份、已变化的启动标识和开机完成属性。计时包含 USB 枚举和轮询延迟。

本次未刷写分区。测试包没有 XNU 或苹果系统卷。结果只覆盖固定程序和一次预定的缺页异常，实际 XNU 读取参数、建立自己的页表和接管异常向量仍需真机验证。

## 怎样验证

1. 固件确认候选区空闲后，[核心 0](../loader/umi26_heartbeat.h) 申请一页代码和 336 KiB 数据，共 352 KiB。检查每个 4 KiB 子区域的地址，写入程序、[六页转换表](../loader/umi26_m11_tables.h)和[固定交接数据](../loader/umi26_m11_handoff.h)，随后回读核对。
2. [核心 7](../loader/umi26_m11_code.h) 从寄存器 x0 取得启动参数物理地址。它建立低地址和高地址两套转换，打开 MMU、指令缓存和数据缓存，跳转到高地址，并将 x0 换成高地址参数指针。
3. 程序检查参数版本、物理及虚拟基址、可用内存、首个空闲地址、命令行和设备树长度。先核对设备树指针，再按固定偏移读取板名、核心编号、PSCI 调用方式和本轮标记。核心 0 还会在下线后重新检查完整的 80 KiB 参数区。
4. 每次心跳检查当前执行页、硬件地址转换、两套页表根、内存属性、缓存开关和交接地址。双方各写独立的 128 字节通信区，显式进行缓存维护，每轮都须收到对方回应。五轮通过证明这条通信路径可用，不能据此推断省略缓存维护也能工作。
5. 第五次回应后，核心 7 读取预留区内故意不映射的一页。异常入口在低地址，保存出错指令、访问地址和处理器报告的原因，恢复原有的控制寄存器后请求下线。核心 0 核实是预定指令的同级读访问触发了第三级地址转换异常，再两次确认下线，清理、释放并复查内存。若启动后缺少可靠的退出证明，保留内存到重启，避免复用。该实验不覆盖任意内核崩溃或固件失去响应。

| 用途 | 高虚拟地址 | 对应物理地址 | 核心 7 权限 |
| --- | --- | --- | --- |
| 程序起点 | `0xfffffff007000000` | `0x103000000` | 只读，可执行，另有相同物理地址的低地址入口 |
| 通信页 | `0xfffffff044000000` | `0x140000000` | 可读写，不可执行 |
| 设备树 | `0xfffffff044040000` | `0x140040000` | 只读，不可执行 |
| 异常测试页 | `0xfffffff044044000` | 无映射 | 预定读指令位于 `0xfffffff007000800` |
| 启动参数 | `0xfffffff044050000` | `0x140050000` | 只读，不可执行 |

## 对照依据和差异

- [小米 10 加载器](https://github.com/EndermanV/hackios-xnu-kernel-umi/blob/eeb043a4fc41fd995aa87db2543250cc0dbde613/devices/xiaomi-mi-10/loader/loader.c#L719-L808) 将启动参数的物理地址交给下一阶段。M11 保留核心 0 的固件环境，只在核心 7 切换。
- [UniXNU-umi 多核检查](https://github.com/reAAAq/UniXNU-umi/blob/3eb72578597d2ca16471b172d45eddc096a34a04/bringup/tools/audit_umi_smp.py#L23-L39) 和[已有的至尊版启动记录对照](ram-paired.md)用于区分启动核心和硬件编号。小米 10 用 0x700 和 SMC，虚拟机用 7 和 HVC。只唤醒一颗辅助核心。
- [Apple 的启动参数定义](https://github.com/apple-oss-distributions/xnu/blob/xnu-12377.121.6/pexpert/pexpert/arm64/boot.h#L45-L59) 和 [ARM64 启动代码](https://github.com/apple-oss-distributions/xnu/blob/xnu-12377.121.6/osfmk/arm64/start.s#L613-L643) 用于对照布局和两套页表的用途。与[电脑上运行的 XNU](../tools/probe_ram_mmu.py)相比，M11 只映射必要的页，不开放完整内存区。设备树的 952 字节只供固定程序核对，还不能证明 XNU 会接受这些数据或能驱动所列设备。

## 电脑复查

沿用 [M7 本地环境](umi-memory.md)，以下命令不访问手机。

```sh
python3 tools/probe_efi_memory.py --umi "$UMI" --firmware "$QEMU_EFI" --handoff
python3 tools/build_loader.py --umi "$UMI" --darwin "$DARWIN" --headers "$HEADERS" --handoff
python3 tools/pack_menu.py --umi "$UMI" --mu "$MU" --handoff
python3 tools/build_loader.py --umi "$UMI" --darwin "$DARWIN" --handoff \
    --check-menu out/umi26-ram-m11/menu.payload
python3 -m unittest discover -s tests
```

| 八核 QEMU 和 EDK2 配置 | 结果 |
| --- | --- |
| 正常 6 GiB 配置，最后触发预期异常 | M11-00-5 |
| 只有 2 GiB，或 EFI 占用候选区 | 两组均为 M11-02-0 |
| 移除高地址代码映射、改坏设备树指针、改坏本轮标记 | 三组均为 M11-15-0 |
| 故意让异常测试页可读 | M11-15-5，五次心跳正常仍判失败 |

这些破坏性变更只在[模拟器的测试入口](../tests/umi26_efi_exchange.c)内构造。其余状态码沿用 [M10](umi-mmu.md)。[只读接收器](../tools/read_umi_report.py)使用 `--handoff` 识别 UMI26M11，安卓恢复单独验证。
