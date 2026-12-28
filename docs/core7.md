# 小米 10 核心 7 真机诊断

第五版中文菜单在一台小米 10 标准版上临时运行了一次。现场读数为状态码 **100**、监控核心 **0**、应答核心 **7**、运行级别 **EL1**、支持 **16 KiB** 分页。Fastboot 确认临时启动后约 123 秒，电脑重新检测到安卓调试设备，约 132 秒确认系统开机完成。这两个时间都包含设备重启过程。

本次只执行核心诊断。没有加载 XNU 或系统卷，没有刷写分区，也没有故意让核心卡死。正常返回安卓已验证，真机故障恢复仍需另外测试。

## 核心 0 如何判定结果

[诊断代码](../loader/umi26_core7.h)沿用[小米 10 启动器](https://github.com/EndermanV/hackios-xnu-kernel-umi/blob/eeb043a4fc41fd995aa87db2543250cc0dbde613/devices/xiaomi-mi-10/loader/loader.c#L2338-L2392)的 PSCI 调用方式。固件接口可参照 [Linux 的 PSCI 定义](https://github.com/torvalds/linux/blob/master/include/uapi/linux/psci.h)和 [Trusted Firmware 的 CPU_ON 实现](https://github.com/ARM-software/arm-trusted-firmware/blob/master/lib/psci/psci_on.c)。

1. 核心 0 检查运行环境、目标入口和应答区地址映射。仅在固件确认目标核心已关闭时，请求启动一次。
2. 核心 7 运行一小段独立代码，读取自己的编号、运行级别和分页能力，写入专用应答区并回传本次请求标记。随后调用 CPU_OFF。
3. 核心 0 检查本次应答和固件报告的下线状态。两者均通过且读数符合预期才显示 100。轮询设有约两秒的计时限制和 2000 次上限。若固件调用本身不返回，轮询超时不能保证恢复。
4. 原菜单继续倒计时，最终请求重启。核心 7 不负责画面、菜单、供电或磁盘操作。

| 状态码 | 含义 |
| --- | --- |
| 0 | 正在等待 |
| 100 | 正确核心已执行、回报、下线 |
| 200 | 启动环境或映射不满足测试要求 |
| 300 至 399 | 核心已开启或正在启动 |
| 400 至 499 | 固件拒绝启动 |
| 500 | 没有及时收到应答 |
| 600 | 应答标记或读数不符 |
| 700 | 未确认下线 |
| 800 至 899 | 无法查询核心状态 |

## 电脑复查

默认打包仍为第四版。沿用[中文菜单构建环境](loader.md)，第五版需要显式选择。下列命令均在电脑上执行。

```sh
python3 tools/build_loader.py --umi "$U" --darwin "$D" --headers "$HEADERS" --core7
python3 tools/pack_menu.py --umi "$U" --mu "$MU" --core7
python3 tools/build_loader.py --umi "$U" --darwin "$D" --core7 --check-menu out/umi26-ram-05/menu.payload
```

[17 组模拟场景](../tests/core7_model.h)覆盖启动、占用、拒绝、无应答、错误应答、计时器停滞、下线失败及环境不匹配等情况。每种情况检查请求次数和返回安卓的菜单逻辑。两次本地构建的 EFI 内容一致，打包时 gzip 时间戳可能使整个镜像的摘要变化。

[内核入口模拟](../tools/probe_ram_entry.py)可额外指定 `--loader out/umi26-ram-05/loader.efi`。工具只接受实测 EFI 版本，在模拟器中执行其备用核心交接入口的 21 条指令，然后执行[实验内核](ram-platform.md)开头的 27 条指令。两份实验文件各用 2048 MiB 和 6335 MiB 输入，抵达标志、参数指针和入口分支检查均通过。测试停在页表切换之前。

真机诊断入口和内核交接入口是两段不同的代码。本次两份内核都没有原启动器查找的 XNULIVE! 标记。下一步需验证内核进度回报、超时回退和页表切换，再考虑独立的真机内核测试。第五版不能启动 iOS。
