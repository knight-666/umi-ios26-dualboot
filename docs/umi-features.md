# 小米 10 核心 0 和 7 的指针认证检查

第六版中文菜单用于评估可选的 arm64e 移植路线。它只读处理器功能标志，沿用[第五版](core7.md)的单次启动、应答、下线和自动返回流程。菜单不含 XNU、iOS、信任缓存或刷写工具。

## 为什么要测

[UniXNU 的同机型记录](https://unixnu.com/zh/devices/umi)报告的是 iPadOS 17.7.11 设置界面。它的 [iPadOS 26.5.2 配置](https://github.com/UniXNU/UniXNU/blob/71222d64edd2abc26488368adf49898a08c5b0ed/profiles/os/ipados-26.5.2-23F84/profile.toml)使用 arm64e。按[架构要求](https://unixnu.com/zh/porting/arm64e)，每个参与启动的核心都要支持地址认证和通用认证，运行环境也要允许使用。

[小米 10 至尊版的移植记录](https://github.com/ClEirayiya/MI10U-ios26/blob/d7ed7c3eb49ef293559cb31c5b78ede7ccd3a3a0f90537cc04be37140a5fc582/docs/cas-ios26-status.md)涉及另一套启动环境，报告了部分桌面画面及 SpringBoard 崩溃。它没有证明标准版能直接装入 UniXNU 的 arm64e 组件。本项目当前的无扩展 ARM64 实验内核可以独立测试。

## 真机结果

[U6 真机回传](umi-usb-report.md)状态码为 100。核心 0 和核心 7 的地址认证、通用认证均为“未报告”。自动返回安卓后复查，8 条功能记录仍未列出 paca 和 pacg。暂不能把依赖原生指针认证的 arm64e 组件当作本机可用的输入。这个结果不影响单独测试当前 ARM64 实验内核。

## 两种检查

在电脑上用已获授权的 USB 连接执行 `python tools/probe_android.py --features`。只在设备代号是 umi 时筛选处理器序号和 Features 行。安卓可能显示全机共有的能力集合。此次读到 8 条处理器记录和 8 条功能记录，均未列出 paca、pacg。缺少标志本身不能判定硬件不支持。

在第六版菜单中，核心 0 和 7 分别在 EL1 读取 [ID_AA64ISAR1_EL1](https://support.arm.com/documentation/111107/2026-06/AArch64-Registers/ID-AA64ISAR1-EL1--AArch64-Instruction-Set-Attribute-Register-1)。核心 7 把读数写到专用应答区后再发布本次请求标记。只有请求匹配、读数符合第五版条件并确认核心下线后，才采用它的功能数据。

| 屏幕项目 | 如何读 |
| --- | --- |
| 状态码 100 | 核心 7 完成启动、应答和下线，不代表处理器具备两种认证能力 |
| 地址认证 | APA 或 API 字段非零时显示“已报告” |
| 通用认证 | GPA 或 GPI 字段非零时显示“已报告” |
| 未报告 | 相应的两个字段均为零 |
| 未知 | 没有得到符合条件的读数 |

该测试不读写密钥，不执行认证指令。它只覆盖两个核心和一个特征寄存器，没有检查 ISAR2 的替代字段、其他核心或各运行级别下的指令支持。即使四格均已报告，也不足以证明 arm64e 可以启动。

## 本地复查

使用[中文菜单构建环境](loader.md)中的本地输入。两个命令行工具都使用 `--features` 选择第六版。保留第四、五版的独立输出目录。

```sh
python3 tools/build_loader.py --umi "$UMI" --darwin "$DARWIN" --headers "$HEADERS" --features
python3 tools/pack_menu.py --umi "$UMI" --mu "$MU" --features
python3 tools/build_loader.py --umi "$UMI" --darwin "$DARWIN" --features \
    --check-menu out/umi26-ram-06/menu.payload
```

电脑测试覆盖 64 个单独置位的输入、组合输入、无效读数和 17 种核心监控场景。验证启动包内只有 EFI 和菜单标志。两次编译的 EFI 相同，启动固件和前置引导代码与已测试的第五版一致。仓库不收录启动包或设备标识。
