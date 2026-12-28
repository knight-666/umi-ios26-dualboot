# 小米 10 内存映射实验

**离线诊断，完整内核链接仍然失败。** 在 [DriverKit 基线](driverkit.md)之外试编译了一个实验性 `pmap.o`。其作用是管理虚拟地址与物理内存的对应关系。本轮没有启动手机，没有改动安卓分区，也没有验证 iOS 26.6.2 用户态能否使用该内核。

## 试链接结果

| 链接器报告 | DriverKit 基线 | 加入实验对象 |
| --- | ---: | ---: |
| 有内核目标文件直接引用 | 129 | 3 |
| 只列出导出清单要求 | 74 | 67 |
| 合计 | 203 | 70 |

原清单中有 134 项得到定义，新出现 1 项 `sart_bootstrap`。三个直接引用如下。导出清单中的另外 67 项仍须处理，其中包括 Apple 设备地址转换接口。没有删除导出项，也没有把未实现的硬件操作改为返回成功。

| 引用方 | 仍缺的实现 | 核对重点 |
| --- | --- | --- |
| [arm_vm_init](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/osfmk/arm64/arm_vm_init.c#L2164-L2171) | `ml_enable_monitor` | 平台监控机制及启动交接 |
| [sysctl_load_devicetree_entries](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/bsd/kern/kern_mib.c#L753) | `ml_device_is_prod_fused` | 真实硬件的生产状态，不能靠机型推断 |
| [pmap_bootstrap](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/osfmk/arm/pmap/pmap.c#L2333-L2337) | `sart_bootstrap` | 设备访问内存的限制、平台数据和启动时序 |

## 这个对象的局限

[构建工具](../tools/build_umi_pmap.py)从已核对摘要的 XNU 12377.121.6 建立单独的临时副本。它把[两行缺失的头文件引用](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/osfmk/arm/pmap/pmap.c#L87-L88)替换为[实验性接口](../kernel/umi26_pmap.inc)，保留原函数体和硬件调用。缺少真实的 sart.h、uat.h，外部声明基于当前调用方式，参数、返回值和二进制兼容性都未获平台方确认。新目录中检查了 `sart_bootstrap` 仍为未定义外部引用。常规构建仍缺这两份头文件和四份 AMCC 源文件。

- 缓存操作复用 XNU 的[非 Apple ARM64 实现](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/osfmk/arm64/caches_asm.s#L301-L355)。工具检查实际目标文件中的跳转、数据同步屏障和缓存清理指令。主机测试只验证调用和参数，不证明真实缓存一致性。
- 故障日志使用[公开的页表标记说明](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/osfmk/arm/pmap/pmap_data.h#L180-L195)。公开的 [pt_desc 结构](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/osfmk/arm/pmap/pmap_data.h#L869-L895)只给出 CPU 端成员。共享指针槽的解释是实验假设，仅用于显示错误归属，不参与权限判断。
- 本地归档有 1,003 个成员，含 1,002 个清单内对象和额外的 LLVM 性能统计对象。没有匹配的 UMI 平台库与完整内核运行库，仍沿用上轮 Theos 诊断链接条件。归档不能交给启动器。

## 测试与复现

在[上轮实验目录](driverkit.md)中执行。需要同一版 LLVM 20 的 llvm-extract 和 llvm-objdump。以下命令只读原构建，输出到新目录。用实际目录替换示例中的 rebuilt，保留上一轮的 link.log 路径为 OLD_LOG。

```bash
cd "$LAB"
python3 "$REPO/tools/build_umi_pmap.py" rebuilt/updated.list mm-test
UMI_ENV="$UMI_ENV" bash "$REPO/tools/diagnose_umi_link.sh" "$LAB/mm-test/input.list"
```

链接器会报告错误。将本次 diagnostic 目录中的 link.log 路径设为 NEW_LOG，再执行以下命令。

```bash
python3 "$REPO/tools/link_gaps.py" "$OLD_LOG" "$NEW_LOG" mm-test/gaps.csv \
  --filelist mm-test/input.list --archive mm-test/umi26-pmap-diagnostic.a
python3 "$REPO/tools/run_pmap_probe.py" mm-test/pmap-test.macho
```

完整试链接使用整个 pmap.o。独立测试从同一份源码提取 5 个函数和 2 个地址边界变量，用 Unicorn 执行 ARM64 指令。56 组检查覆盖 16 KiB 页、跨 4 GiB、空区间、上下界、39 位虚拟地址和 32 MiB 共享区块。输入为合成样本。测试未运行页表初始化、实际映射、设备驱动或平台保护代码。

## 核对内存预留区

[地址检查函数](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/osfmk/arm/pmap/pmap_data.h#L63-L78)只比较上下界。连续区间内部仍可能有固件或屏幕占用的内存。可用含原厂设备树的本地 Android v2 boot.img 离线检查，需安装 fdtget。以下参数来自模拟器样本，不是建议使用的物理地址。

```bash
python3 tools/check_umi_ram.py /path/to/boot.img 0x100000000 0x80000000
```

三份 Kona 参考树各有 22 个固定区间和 12 个没有固定地址的预留节点。每份树的 /memory/reg 都是全零占位值。上例返回 2，实际内存范围未知。另用 0x9c000000 开始的 16 KiB 样本测试，三份树均检出显示预留区重叠。返回 1 表示发现冲突，0 仅表示已读到的静态节点没有冲突。还需要引导时的真实内存图，不能根据静态设备树决定写入位置。
