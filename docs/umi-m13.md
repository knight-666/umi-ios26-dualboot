# M13 核心 7 的中断控制器和计数器读数

[M12](umi-m12.md) 已在小米 10 真机完成实验 XNU 的早期内存初始化，停在设置中断控制器之前。M13 在同一位置增加一轮只读检查，目的是确认固件把中断控制器和定时器留在什么状态。此版本不唤醒中断控制器、不修改中断路由、不设置定时器，也不读取会确认中断的 IAR。

## 电脑测试

| 环境 | 观察到的结果 |
| --- | --- |
| 八核虚拟机、EDK2、GICv3、6 GiB | 直接链接和合并链接的 XNU 都返回 `M13-00-4-1B`。找到了核心 7，分发器通过检查，系统寄存器接口已启用，计数器在走。核心 7 的中断接口尚未唤醒，虚拟定时器处于关闭状态 |
| 内存不足、地址冲突 | 分别返回 `M13-02-0-00`，未启动 XNU |
| 缺少启动随机数 | 返回 `M13-20-0-00`，未启动 XNU |
| 单核模拟器、小米 10 的启动代码和内核 | 用两份模拟寄存器数据分别测试能找到、找不到核心 7 的情况。两次都跳过了不支持的寄存器读取，到达请求下线的 SMC 指令之前，未执行这条指令 |

单核模拟器没有中断控制器。首次测试直接读取 ICC_SRE_EL1 时触发异常。现先检查 [ID_AA64PFR0_EL1 的 GIC 字段](https://arm.jonpalmisc.com/latest_sysreg/AArch64-id_aa64pfr0_el1)，未声明支持时把该项标为不可用，核心 0 将这类样本判为读数不完整。此检查无法保证固件允许每一次读取。单核测试的寄存器数据来自测试程序，不能据此判断小米 10 中断控制器的实际状态。

## 怎样理解回执

`M13-00-4-1B` 中，00 是运行结果，4 表示到达 XNU 第 4 阶段，最后两位是十六进制状态。成功表示找到了核心 7 的控制器寄存器区域，虚拟计数器有前进，读数通过检查，核心 7 下线并归还了内存。即使成功，也不能据此判定 XNU 已收到定时器中断。

| 位 | 置位时的含义 |
| --- | --- |
| 01 | 通过 GICR_TYPER 的硬件编号找到核心 7 的寄存器区域 |
| 02 | GICD_CTLR 的 Group 1 和亲和路由位已设置，且没有待完成的寄存器写入 |
| 04 | GICR_WAKER 显示核心 7 的中断接口已唤醒 |
| 08 | ICC_SRE_EL1 表示系统寄存器接口已启用 |
| 10 | 两次读取 CNTVCT_EL0 的差值为正且落在检查范围内 |
| 20 | 虚拟定时器已启用 |
| 40 | 虚拟定时器中断已屏蔽 |
| 80 | 虚拟定时器处于启用状态，且定时条件已满足 |

状态 21 表示读数不完整，其他状态沿用 [M12](umi-m12.md)。状态码为零还要求阶段为 4，01 和 10 两位同时置位。频率寄存器应报告 19.2 MHz，计数增量只用于判断是否前进，没有校准时钟频率。

## 读数与回退

[核心 7](../kernel/umi26_irq.c) 使用只读映射访问分发器第一页和设备树声明的 1 MiB 核心寄存器区域。[采样代码](../kernel/umi26_m13.h)按每个区域声明的大小和结束位查找目标，限制计数器轮询次数。它把结果写入单独的缓存行，最后发布完成标记并请求下线。[核心 0](../loader/umi26_m12.h)两次确认核心 7 关闭后，才读取和检查这份记录。无法确认下线时保留整个窗口至重启。USB 只回传结果和标志。

[小米 10 和 10S 的驱动对照](ram-irq.md)记录了 GIC 地址与虚拟定时器中断号。真机配置使用核心编号 0x700 和 SMC，八核虚拟机使用 7 和 HVC，构建工具会拒绝混用这两份内核。

## 复查方法

沿用 [M12 的编译和独立链接步骤](umi-m12.md)。小米 10 的平台配置选择 `--m13`，虚拟机配置选择 `--m13 --paired`，分别链接至新目录。下列 M13 和 PAIRED13 指向各自的 report/standalone。命令只在电脑上运行。

```sh
python3 tools/probe_efi_m12.py --umi "$UMI" --firmware "$QEMU_EFI" --kernel "$PAIRED13/direct.macho" --m13
python3 tools/probe_efi_m12.py --umi "$UMI" --firmware "$QEMU_EFI" --kernel "$PAIRED13/combined.macho" --m13 --quick
python3 tools/build_loader.py --umi "$UMI" --darwin "$DARWIN" --headers "$HEADERS" --m13 "$M13/direct.macho"
python3 tools/probe_m13_umi.py --kernel "$M13/direct.macho" --loader out/umi26-ram-m13/loader.efi
python3 tools/pack_menu.py --umi "$UMI" --mu "$MU" --m13
python3 tools/build_loader.py --umi "$UMI" --darwin "$DARWIN" --check-menu out/umi26-ram-m13/menu.payload
python3 -m unittest discover -s tests
```

[主机接收器](../tools/read_umi_report.py)使用 `--m13` 只读取 UMI26M13 的回执，不发起重启。仅在本地构建的镜像中包含实验 XNU，没有苹果系统卷。
