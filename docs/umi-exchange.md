# M8 真机跨核心内存交换

**小米 10 标准版临时启动一次，电脑收到 M8-00-3。** 状态码 00 表示三轮数据核对、核心 7 下线和内存释放均通过。最后一位是已核对的轮数。测试包没有 XNU 或 iOS 系统卷，没有刷写分区。

手机自动回到安卓。电脑确认同一台设备重新连接、启动标识已改变且开机完成。从请求重启到确认恢复约 143.8 秒，包含轮询延迟。

| 电脑观察到的事件 | 距 Fastboot 确认临时启动 |
| --- | ---: |
| 识别 M8 的 USB 接口 | 12.6 秒 |
| 收到 M8-00-3 | 13.2 秒 |
| 同一台手机重新连接 ADB | 119.2 秒 |
| 安卓启动完成 | 131.3 秒 |

## 这次验证了什么

[第五版](core7.md)在启动器内验证过唤醒和应答。[M7](umi-memory.md)验证过申请和释放 2 GiB 内存。M8 将二者放在同一次启动中，向固件重新申请同一段内存，并确认归属后才读写。

| 轮次 | 物理地址 | 位置 |
| --- | --- | --- |
| 1 | 0x100000000 | 申请区起点 |
| 2 | 0x140000000 | 中点 |
| 3 | 0x17fefc000 | 末尾 1 MiB 日志区之前的最后一个 16 KiB 页起点 |

每处只使用 256 字节。前 128 字节由核心 0 写入，后 128 字节由核心 7 写入。核心 0 生成本轮的序号和 8 个 64 位数据，先回读核对，再公布序号。核心 7 读取数据，逐个和序号进行异或并取反，回写结果、核心编号和运行级别，最后公布回执。核心 0 核对通过才发下一轮。三轮合计每个方向传递 192 字节的测试数据。

[实现](../loader/umi26_exchange.h)参考了[小米 10 加载器的跨核心交接](https://github.com/EndermanV/hackios-xnu-kernel-umi/blob/eeb043a4fc41fd995aa87db2543250cc0dbde613/devices/xiaomi-mi-10/loader/loader.c#L2368-L2395)和 [UniXNU-umi 对核心编号的检查](https://github.com/reAAAq/UniXNU-umi/blob/3eb72578597d2ca16471b172d45eddc096a34a04/bringup/tools/audit_umi_smp.py#L24-L39)。真机使用 SMC 和 0x700，QEMU 使用 HVC 和 7。核心 7 从 EFI 内的短程序执行，地址转换关闭，没有使用共享栈。核心 0 显式维护缓存，收发分开对齐。

核心 0 只请求唤醒一次。确认三轮成功并连续两次查到核心 7 已关闭后，才清理三个区域、释放页面并核对空闲状态。唤醒请求已被接受但未确认安全结束时，保留申请区直到重启。测试不开放任意地址读写接口。电脑只查询只读的 M8 状态和轮数，原始记录留在本地。

**边界** 这次证明了三个位置在此交接方式下可以双向传递数据。尚未验证整个 2 GiB、两颗核心都开启缓存后的自动一致性、从申请区执行代码、XNU 页表切换、内核卡死后的恢复。后续每次仍需重新确认内存归属。

## 如何读结果

| 状态码 | 含义 |
| --- | --- |
| 00 | 三轮完成，确认下线和内存释放 |
| 01 到 08 | 沿用 [M7](umi-memory.md) 的内存和固件状态 |
| 10 到 13 | 依次为运行环境不符、目标核心忙、地址映射不符、启动请求被拒绝 |
| 14 或 15 | 等待回执超时，或数据、序号、运行级别、核心编号不符 |
| 16 或 17 | 下线超时，或查询核心状态失败 |
| 18 | 核心 0 写入后回读不符 |

电脑接收器使用单独的 UMI26M08 接口。只认 00 和三轮同时出现的成功结果。安卓恢复由同一台设备的开机标识和开机完成属性单独核对。

## 电脑复查

沿用 [M7 的构建环境](umi-memory.md)。八核 QEMU 加载 AArch64 EDK2，两轮测试均验证了正常交换、内存不足、地址冲突三种情况。独立的[监控测试](../tests/umi26_exchange.c)覆盖 18 种情况，包括过期回执、末轮数据损坏、下线失败和内存释放异常。

```sh
python3 tools/probe_efi_memory.py --umi "$UMI" --firmware "$QEMU_EFI" --exchange
python3 tools/build_loader.py --umi "$UMI" --darwin "$DARWIN" --headers "$HEADERS" --exchange
python3 tools/pack_menu.py --umi "$UMI" --mu "$MU" --exchange
python3 tools/build_loader.py --umi "$UMI" --darwin "$DARWIN" --exchange \
    --check-menu out/umi26-ram-m8/menu.payload
python3 -m unittest discover -s tests
```

[接收器](../tools/read_umi_report.py)的 --exchange 参数仅监听 M8。它不会发出启动或刷写命令。
