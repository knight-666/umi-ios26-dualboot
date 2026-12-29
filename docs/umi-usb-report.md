# 小米 10 启动诊断的 USB 回传

**U6 已在小米 10 标准版完成一次无人值守临时启动、USB 回传和自动返回安卓。** 第六版普通菜单只把测试值画在手机上。单独的 U6 版会在同一次菜单倒计时内响应电脑查询，两者使用不同的输出目录。U6 屏幕上方左右各有一个亮色方块。两个方块只标识版本，不代表电脑已收到结果。

## 真机结果

电脑收到的状态码为 100，两颗核心的标志值均为 0。对应的解码结果是核心 7 正常启动、应答、下线，核心 0 和 7 都没有通过 ISAR1 报告地址认证或通用认证。与一次读取失败不同，四项都取得了有效的“未报告”读数。参见[检测范围](umi-features.md)。

| 电脑观察到的事件 | 距 Fastboot 确认临时启动 |
| --- | ---: |
| 识别 U6 的 USB 接口 | 13.0 秒 |
| 收到检测结果 | 13.6 秒 |
| 同一台手机重新连接 ADB | 120.7 秒 |
| 安卓开机完成，启动标识已改变 | 129.3 秒 |

从发出安卓重启请求到确认开机完成约 142.3 秒。这是一台设备的一次观测，含轮询延迟。只临时发送了一次菜单包，没有刷写分区，也没有验证异常卡死后的自动恢复。原始事件和报告只保存在电脑本地。

## 可以读到什么

电脑使用 `fastboot -s UMI26U06 getvar umi26-report` 查询当前菜单。UMI26U06 是本实验给 USB 接口设置的固定测试名称，不是手机序列号，也不能用于证明设备身份。同一时间只连接一台测试机。

回复包含[核心测试状态码](core7.md)和[核心 0、7 的功能标志](umi-features.md)。例如，模拟测试返回 `U6-100-1-2`，代表核心 7 的应答和下线流程成功，模拟核心 0 只报告地址认证，模拟核心 7 只报告通用认证。数字 0 表示该寄存器两项均未报告，3 表示两项均报告，X 表示未知。状态码不为 100 时核心 7 始终返回 X。

这个接口没有内核日志、屏幕图片、地址、密钥或设备标识。报告只在菜单运行期间有效。电脑错过本次连接后，无法通过安卓追回该报告。

## 测试和限制

[构建脚本](../tools/build_loader.py)使用[已固定版本的小米 10 启动器](https://github.com/EndermanV/hackios-xnu-kernel-umi/blob/eeb043a4fc41fd995aa87db2543250cc0dbde613/devices/xiaomi-mi-10/loader/loader.c#L4060-L4097)启动 USB 控制器。在临时构建目录中移除通用命令分派和等待连接的循环。[回传代码](../loader/umi26_report.h)每次只处理一个控制器事件，其他请求返回失败。未连接、回复尚未取走或控制器初始化返回失败时，菜单仍可继续倒计时。若固件调用本身卡死，电脑无法通过这条通道保证恢复。异常时仍可能需要手动长按电源键。

电脑端模拟验证包括断线重连、无响应、异常长度、未知命令、收发失败、模拟回复解析和超时退出。真机只验证了正常路径。测试包只含菜单，不启动 XNU。

## 本地复查

使用[已有菜单构建环境](loader.md)。命令只构建和检查本地文件。

```sh
python3 tools/build_loader.py --umi "$UMI" --darwin "$DARWIN" --headers "$HEADERS" --usb-report
python3 tools/pack_menu.py --umi "$UMI" --mu "$MU" --usb-report
python3 tools/build_loader.py --umi "$UMI" --darwin "$DARWIN" --usb-report \
    --check-menu out/umi26-ram-u6/menu.payload
python3 -m unittest discover -s tests
```

[电脑接收器](../tools/read_umi_report.py)可以提前运行。它只查询 U6，默认等 150 秒。成功时 `--save` 将解析后的字段存入 Git 忽略的 local 目录，不记录原始 USB 输出。接收器不会重启手机或发送镜像。成功读取报告后，还需另外确认安卓开机完成。

```sh
python tools/read_umi_report.py --fastboot "$FASTBOOT" --timeout 150 --save
```

真机试验时由本地脚本独立核对安卓恢复。随后将这项检查加入接收器，使用模拟测试复查，未为此再次重启手机。需要同时观察安卓时，在同一台手机已授权 ADB 且开机完成的状态下启动接收器。

```sh
python tools/read_umi_report.py --fastboot "$FASTBOOT" --watch-android "$ADB" --save
```

接收器本身不会重启手机。它在回传成功或等待超时后，最多再轮询约 210 秒。只有设备匹配、启动标识已改变、系统报告开机完成才将 android_return_confirmed 记录为真。设备序列号和启动标识只在内存里比较，均不写入结果。缺少报告或未确认安卓恢复时返回 3。检测本身的结果仍需查看 status 和 core7_cycle_ok。
