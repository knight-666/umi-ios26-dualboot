# 来源、许可与公开范围

这里公开的是小米 10 的适配研究。各上游的许可只覆盖相应内容。本仓库尚未为其余原创部分选定统一许可证。公开可读、可在 GitHub 上 Fork，不代表所有内容都能自由再分发。参见 [GitHub 的许可说明](https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/customizing-your-repository/licensing-a-repository)。

## 哪些可以放上来

| 内容 | 本仓库的做法 |
| --- | --- |
| 自己有权发布的源码、硬件参数、测试和说明 | 记录来源和验证方法。只贴脱敏的结论或必要片段。 |
| 第三方代码、补丁、修改脚本里的原文、生成文件 | 逐文件核对许可。标明上游链接、版本、修改内容与日期，保留原声明并履行相应义务。授权不清时只贴公开来源链接。 |
| iOS 镜像或组件、Apple SDK 和工具、手机专有固件、分区备份 | 不上传。也不将它们改成数组、差分包或下载附件。 |
| DriverKit 生成包、内核和启动镜像、对象库、完整构建目录 | 本项目暂不分发。先查明所有输入、生成物和目标用途的授权。 |
| 账号、令牌、签名密钥、设备标识、未脱敏日志 | 不公开。截图、提交说明、Issue、PR、Actions 日志和缓存也要检查。 |

Git 忽略规则只影响未跟踪文件。推送前按[贡献指南](CONTRIBUTING.md)检查。另查 Releases 和 [Actions 下载包](https://docs.github.com/en/actions/how-tos/manage-workflow-runs/download-workflow-artifacts)，后者可以在没有 Release 的情况下对有读取权限的已登录用户开放。不要重新运行旧版上传任务。

## 使用的来源

2026-12-28 对照 [HakiOS common 的分目录许可](https://github.com/oosexgang/hakios-xnu-kernel/blob/af2c28996adea7dabcc63fe323a8170e1e8b9dd3/NOTICE.md)和[红米 K40 的硬件描述](https://github.com/xiongnemo/hakios-alioth27/blob/7a72a4809f6b7bd17fe20ea57b1332deb6298a97/arch/arm64/boot/dts/alioth/soc.dtsi#L174-L185)，新增主板接口选择和部分链接诊断。根据小米 10 本地设备树及安卓驱动链接，调整启动器补丁、设备配置和内核检查中的外设范围。上游生成工具、生成的主板表和内核对象未随仓库分发。详见[对照记录](docs/common26.md)。

- `loader/umi26.patch` 包含[小米 10 启动器](https://github.com/EndermanV/hackios-xnu-kernel-umi/blob/eeb043a4fc41fd995aa87db2543250cc0dbde613/devices/xiaomi-mi-10/loader/loader.c)原行。2026-12-27 的改动涉及内存窗口、参数及启动菜单。上游把该启动器和设备层列入 MIT，内核部分另列 APSL。保留[上游声明及 MIT 全文](LICENSES/HakiOS.txt)，其中上游所称的 LICENSE.APSL 对应这里的 [APSL 2.0](LICENSES/APSL-2.0.txt)。
- 2026-12-28 在该启动器交接前加入[内存布局检查](kernel/umi26_layout.h)，并更新板级测试。设备树槽和参数页的大小、顺序及地址换算依据见[测试记录](docs/xnu-probe.md)。
- 2026-12-28 新增的 `kernel/umi26_dma.c` 和配套工具仅用于[设备编号分类实验](docs/umi-dma.md)。文中列明设备树规范、小米公开配置与本地测量的区别。未附原厂设备树、提取表或手机日志。
- `devices/umi/` 在 2026-12-27 参照上述设备参数及 [darwin 分支的设备描述格式](https://github.com/oosexgang/hakios-xnu-kernel/blob/f52ccab49d3ac6e22d2eed7f984e6f76984ef154/NOTICE.md)编写。保留其[格式相关 MIT 声明](LICENSES/Darwin-MIT.txt)。该仓库不同目录使用不同许可。
- `loader/umi26_labels.h` 是[菜单文字渲染结果](docs/loader.md)，使用 Noto Sans SC。仓库不包含字体文件。参见[字体许可](https://github.com/google/fonts/blob/main/ofl/notosanssc/OFL.txt)和 [OFL 使用说明](https://openfontlicense.org/ofl-faq/)。
- 2026-12-28 更新第四版菜单文字，在小米 10 启动器中加入启动核心、运行级别、16 KiB 分页和内存图的只读观察。没有附带 UEFI 固件、设备内存图或打包结果。
- `kernel/` 和 `tools/prepare_umi_xnu.py`、`tools/build_umi_pmap.py` 等对接 [Apple XNU 12377.121.6](https://github.com/apple-oss-distributions/xnu/tree/ac9718fb1af618d5ce8678d0dc6e8a58f252216f)。2026-12-27 至 28 的研究涉及早期启动、板级配置、编译及内存映射。脚本包含定位原代码的片段。对来自 XNU 的内容按原文件许可核对，不能把上游设备层的 MIT 推及 XNU 或整个 SDK。

### 涉及 XNU 时

按[该版本的原始许可](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/APPLE_LICENSE)及各文件声明判断适用范围。对于 APSL 2.0 覆盖的内容，重点检查第 2.1 至 2.3 条。

1. 保留版权、许可和免责声明，按要求随附[许可全文](LICENSES/APSL-2.0.txt)。
2. 对受许可约束的修改，在每个相应文件补齐附件 A 声明并显著注明改动及日期。目录说明不能替代文件内声明。
3. 对外部署这些修改时，按 APSL 向接收者或公众提供相应修改源码。期限覆盖对外部署期间，且自首次对外部署起至少 12 个月。若仅分发可执行目标代码，还须在代码和相关文档中显著说明源码的许可和获取方式。

还要单独核对 [iOS 26 软件许可](https://www.apple.com/legal/sla/docs/iOS26_iPadOS26.pdf)和 [Xcode 与 Apple SDK 协议](https://www.apple.com/legal/sla/docs/xcode.pdf)中对设备、用途和再分发的限制。公开 XNU 源码的许可不会授予在小米手机上使用 iOS 的权利。移到本地也不能自动解决工具和 SDK 的使用许可问题。

## 随机数服务实验

[本地构建工具](tools/umi_rng_provider.py)引用 [HakiOS common 的 crypto 目录](https://github.com/oosexgang/hakios-xnu-kernel/tree/af2c28996adea7dabcc63fe323a8170e1e8b9dd3/crypto)。仓库收录文件名和版本校验值，不包含该目录的源码或生成的对象。使用前请核对[上游说明](https://github.com/oosexgang/hakios-xnu-kernel/blob/af2c28996adea7dabcc63fe323a8170e1e8b9dd3/NOTICE.md)。

## 参考项目的发布方式

[小米 10 项目](https://github.com/EndermanV/hackios-xnu-kernel-umi/blob/eeb043a4fc41fd995aa87db2543250cc0dbde613/LICENSE)按目录标注许可。[darwin 分支](https://github.com/oosexgang/hakios-xnu-kernel/blob/f52ccab49d3ac6e22d2eed7f984e6f76984ef154/tools/check-publishable.sh)另有公开前检查。本项目借鉴这两点。[小米 10 至尊版](https://github.com/ClEirayiya/MI10U-ios26/tree/d7ed7c3eb49ef293559cb31c5b78ede7ccd3a3a0f90537cc04be37140a5fc582)和 [K30 Pro](https://github.com/luuu20309/k30pro-ios26-port/tree/9020f21808e24717cfff3506981632241d4b81c6)的说明都区分了适配资料与闭源镜像。其他项目公开的文件仍需逐一核实授权。
