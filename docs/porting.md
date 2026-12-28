# 小米 10 标准版移植方案与源码依据

**建议保留小米 10 启动菜单的 Android 分支，用 HakiOS 的新版公共代码适配 umi。** K30 Pro 的驱动用于核对骁龙 865 的共性，至尊版的实验记录用于定位跨版本问题。已完成电脑端配置生成、[启动器编译与菜单打包验证](loader.md)。三份机型仓库还不足以直接生成可用的双系统镜像。

## 一、代码从哪里来

| 代号 | 固定提交 | 在本项目中的用途 |
| --- | --- | --- |
| U · 小米 10 | [EndermanV / eeb043a](https://github.com/EndermanV/hackios-xnu-kernel-umi/blob/eeb043a4fc41fd995aa87db2543250cc0dbde613/devices/xiaomi-mi-10/uefi/README.md#L98-L151) | 设备参数、临时启动、单槽菜单、Android 交接与硬件驱动。原作者的双系统记录对应 iOS 16.5 |
| L · K30 Pro | [luuu20309 / 9020f21](https://github.com/luuu20309/k30pro-ios26-port/blob/9020f21808e24717cfff3506981632241d4b81c6/README.md#L19-L30) | 作者报告的 26.6.2 系统应用、Adreno 650 与 QCA6390 参考。没有在标准版上复现这些结果 |
| C · 小米 10 至尊版 | [ClEirayiya / d7ed7c3](https://github.com/ClEirayiya/MI10U-ios26/blob/d7ed7c3eb49ef293559cb31c5b78ede7ccd3a3a0f90537cc04be37140a5fc582/README.md#L1-L18) | 旧启动器加载新内核的实验。作者报告桌面进程启动后仍有显示问题 |
| D · 新版公共代码 | [oosexgang / f52ccab](https://github.com/oosexgang/hakios-xnu-kernel/blob/f52ccab49d3ac6e22d2eed7f984e6f76984ef154/README.md#L1-L17) | 评估用的 XNU 12377.121.6 构建框架及驱动接口。选用它是因为 C 的后期实验依赖 HakiOS，新版不一定与作者本地版本一致 |

**为什么还需要 D。** [L 的打包程序](https://github.com/luuu20309/k30pro-ios26-port/blob/9020f21808e24717cfff3506981632241d4b81c6/scripts/build_boot_img.py#L12-L28)依赖作者工作目录里的工程、旧镜像、`repack_boot.py` 和[已有目标文件列表](https://github.com/luuu20309/k30pro-ios26-port/blob/9020f21808e24717cfff3506981632241d4b81c6/scripts/build_boot_img.py#L105-L125)。C 仍有[早期合并脚本](https://github.com/ClEirayiya/MI10U-ios26/blob/d7ed7c3eb49ef293559cb31c5b78ede7ccd3a3a0f90537cc04be37140a5fc582/scripts/merge-cas.sh#L1-L15)，但[近期启动记录](https://github.com/ClEirayiya/MI10U-ios26/blob/d7ed7c3eb49ef293559cb31c5b78ede7ccd3a3a0f90537cc04be37140a5fc582/README.md#L53-L66)另用本地内核树和 `mkpay3.py`。三份机型仓库的固定版本都未提供完整的这些构建输入。D 的模板、设备表和打包工具可公开检查，应先固定版本，再逐项接入。

**两套 26 驱动有多少重复。** 逐个比较 L 和 C 的 `kernel/`，只统一 CRLF 与 LF。59 个同路径文件中 56 个相同。`adreno650/` 下 31 个文件全部相同，包含许可证。不同的是 `lmi_battery.h`、`lmi_buttons.c` 和 `wifi/lmi_wifi_lx.c`。C 另有 4 个文件，L 独有手电筒源码和 `IOPMPowerSource.cpp`。这个结论只适用于仓库里的文件，不能证明发布者实际运行的两套内核相同。

## 二、第一步，打通新内核与小米 10 启动器

### 已放入本仓库的代码

[board.dts](../devices/umi/board.dts) 与 [soc.dtsi](../devices/umi/soc.dtsi) 是供 D 读取的设备描述。基础数据来自[U 的 platform_umi](https://github.com/EndermanV/hackios-xnu-kernel-umi/blob/eeb043a4fc41fd995aa87db2543250cc0dbde613/devices/xiaomi-mi-10/loader/loader.c#L598-L605)，PSCI 默认方式来自[启动器的选择逻辑](https://github.com/EndermanV/hackios-xnu-kernel-umi/blob/eeb043a4fc41fd995aa87db2543250cc0dbde613/devices/xiaomi-mi-10/loader/loader.c#L3573-L3577)。初版使用软件调暗，外设列表留空，不声明存储写入范围。

对固定版本 D 运行 `tools/boards.py --devices devices check` 和 `gen`，在含上游另外两个设备的测试目录中通过校验。产出的 `platforms.h`、`board_table.h`、`user_boards.h` 均含 umi，另有 `board_fields.h`。这些表是中间文件。D 的设备表必须进入实际内核构建才会生效。保留 U 的启动器时也要单独修改它的交接逻辑。

### 接口差异与验收要求

下表是完整移植的目标。新版参数布局和主板名称已在独立的 [UMI 启动器补丁](../loader/umi26.patch) 中实现并做过离线测试。目标内核的实际接收情况仍需验证。

| 位置 | 看到的差异 | 建议改动与验收 |
| --- | --- | --- |
| [U 的 loader.c](https://github.com/EndermanV/hackios-xnu-kernel-umi/blob/eeb043a4fc41fd995aa87db2543250cc0dbde613/devices/xiaomi-mi-10/loader/loader.c#L52-L72)和[D 的 src/xnu.h](https://github.com/oosexgang/hakios-xnu-kernel/blob/f52ccab49d3ac6e22d2eed7f984e6f76984ef154/arch/arm64/boot/src/xnu.h#L5-L33) | 两边命令行数组分别为 608、1024 字节。按 ARM64 常规对齐计算，`bootFlags` 偏移为 720、1136，`memSizeActual` 偏移为 728、1144。两边版本号相同也会读错 | 先在 U 的加载器中分出专用 26 交接函数，保持 16.5 的结构不变。26 路径对齐 D 和目标 XNU 源码树里的 `pexpert/pexpert/arm64/boot.h`，编译时校验大小与偏移，长度超限立即报错。用模拟参数验证内存大小、帧缓冲和设备树地址。C 曾遇到[同类早期故障](https://github.com/ClEirayiya/MI10U-ios26/blob/d7ed7c3eb49ef293559cb31c5b78ede7ccd3a3a0f90537cc04be37140a5fc582/docs/cas-ios26-status.md#L28-L29) |
| [U 写入设备树](https://github.com/EndermanV/hackios-xnu-kernel-umi/blob/eeb043a4fc41fd995aa87db2543250cc0dbde613/devices/xiaomi-mi-10/loader/loader.c#L3564-L3578)和[D 读取设备树](https://github.com/oosexgang/hakios-xnu-kernel/blob/f52ccab49d3ac6e22d2eed7f984e6f76984ef154/drivers/board/board.c#L32-L63) | U 写 `/chosen/hakios-board`，D 查找 `/chosen/darwin-board` | 在已确认是 umi 的 26 路径增加后者并保留旧属性。核对[D 的写法](https://github.com/oosexgang/hakios-xnu-kernel/blob/f52ccab49d3ac6e22d2eed7f984e6f76984ef154/arch/arm64/boot/src/run.c#L500-L508)、结尾空字符和生成的主板表。名称缺失、冲突或识别错误时应返回菜单 |
| [U 的参数检查](https://github.com/EndermanV/hackios-xnu-kernel-umi/blob/eeb043a4fc41fd995aa87db2543250cc0dbde613/devices/xiaomi-mi-10/loader/loader.c#L2884-L2897)和[D 的驱动调度](https://github.com/oosexgang/hakios-xnu-kernel/blob/f52ccab49d3ac6e22d2eed7f984e6f76984ef154/drivers/board/drivers.c#L112-L160) | U 使用 `umi_touch`、`umi_keys` 等参数，D 由设备特性和自己的开关决定启动哪些驱动 | 单独维护 26 的已验证参数表，先保留最小启动项。未知选项要报错，禁止照搬整行旧配置。每个外设只注册一个驱动 |
| [U 的保留内存](https://github.com/EndermanV/hackios-xnu-kernel-umi/blob/eeb043a4fc41fd995aa87db2543250cc0dbde613/devices/xiaomi-mi-10/uefi/files/Platforms/Xiaomi/umiPkg/Library/MemoryMapLib/MemoryMapLib.c#L55-L61)和[D 的内存约定](https://github.com/oosexgang/hakios-xnu-kernel/blob/f52ccab49d3ac6e22d2eed7f984e6f76984ef154/arch/arm64/boot/src/conventions.h#L28-L43) | U 的载荷区共 64 MiB，旧打包器留出 1 MiB 日志空间。D 将日志预留在另一处，计算可用内存时扣除预留 | 打包前分别检查固件、载荷、日志、系统卷和内核运行区的范围。保留[U 仅用内存记录日志的行为](https://github.com/EndermanV/hackios-xnu-kernel-umi/blob/eeb043a4fc41fd995aa87db2543250cc0dbde613/devices/xiaomi-mi-10/loader/loader.c#L346-L357)，不得把系统卷塞进 63 MiB 的载荷里 |

## 三、Android 必须能回来

两个阶段的处理方式不同，必须分别测试。

1. **临时菜单。** 沿用[U 的 rammenu.c](https://github.com/EndermanV/hackios-xnu-kernel-umi/blob/eeb043a4fc41fd995aa87db2543250cc0dbde613/devices/xiaomi-mi-10/loader/rammenu.c#L1-L6)和[监督返回路径](https://github.com/EndermanV/hackios-xnu-kernel-umi/blob/eeb043a4fc41fd995aa87db2543250cc0dbde613/devices/xiaomi-mi-10/loader/loader.c#L2399-L2406)。原菜单默认 Android，未确认等 90 秒，受监督的 iOS 测试窗口为 240 秒。原作者曾测过[正常启动和受控失败后回安卓](https://github.com/EndermanV/hackios-xnu-kernel-umi/blob/eeb043a4fc41fd995aa87db2543250cc0dbde613/devices/xiaomi-mi-10/uefi/README.md#L262-L278)。这依赖原厂 Android 启动链仍在、监督核心能继续工作。新内核死锁时能否返回还要验证。
2. **常驻菜单。** 原测试机只有一个 128 MiB 的 `boot` 和独立 `recovery`。常驻菜单会占用现有 `boot`，不能假设有空闲 B 槽。保留[menu_android.py](https://github.com/EndermanV/hackios-xnu-kernel-umi/blob/eeb043a4fc41fd995aa87db2543250cc0dbde613/devices/xiaomi-mi-10/experimental/native-usb/tools/menu_android.py#L19-L56)对原始 Android 镜像的版本和内容检查，以及[menu-android.h](https://github.com/EndermanV/hackios-xnu-kernel-umi/blob/eeb043a4fc41fd995aa87db2543250cc0dbde613/devices/xiaomi-mi-10/experimental/native-usb/tools/menu-android.h#L16-L68)对 Linux 内核、初始内存盘与设备树的交接。现有检查只针对 MIUI V14.0.4.0.TJBCNXM 的指定镜像，其他系统版本要独立验证。原作者后一次组合镜像为[112,357,376 字节](https://github.com/EndermanV/hackios-xnu-kernel-umi/blob/eeb043a4fc41fd995aa87db2543250cc0dbde613/devices/xiaomi-mi-10/uefi/README.md#L197-L225)，这个大小不能推算新版一定装得下。
3. **处理失败循环。** [daily-boot-menu.patch](https://github.com/EndermanV/hackios-xnu-kernel-umi/blob/eeb043a4fc41fd995aa87db2543250cc0dbde613/devices/xiaomi-mi-10/experimental/native-usb/patches/daily-boot-menu.patch#L234-L266)会先保存选择，倒计时结束就启动当前项。测试版应默认 Android，选择 iOS 只生效一次，等 iOS 完成健康检查才允许保存偏好。菜单记录异常、镜像缺失时仍应可进入 Android。恢复分区保持原状。
4. **补齐可重建的打包流程。** [build-hardware-profile.py](https://github.com/EndermanV/hackios-xnu-kernel-umi/blob/eeb043a4fc41fd995aa87db2543250cc0dbde613/devices/xiaomi-mi-10/experimental/native-usb/tools/build-hardware-profile.py#L359-L405)读取旧归档中的 `developer-long.img`、`slot0.img`、`ufs-disk-menu.c` 和特定版本的加载器。[U 也说明补丁依赖前置实验](https://github.com/EndermanV/hackios-xnu-kernel-umi/blob/eeb043a4fc41fd995aa87db2543250cc0dbde613/devices/xiaomi-mi-10/experimental/native-usb/README.md#L97-L102)。应把原厂镜像、加载器源码、菜单资源、内核与辅助卷变成明确的构建输入，按版本记录来源和校验值。任何输入不符就停止。保留[载荷大小检查](https://github.com/EndermanV/hackios-xnu-kernel-umi/blob/eeb043a4fc41fd995aa87db2543250cc0dbde613/devices/xiaomi-mi-10/experimental/native-usb/tools/build-hardware-profile.py#L418-L430)。旧版 USB 绑定[针对 20F66](https://github.com/EndermanV/hackios-xnu-kernel-umi/blob/eeb043a4fc41fd995aa87db2543250cc0dbde613/devices/xiaomi-mi-10/experimental/native-usb/README.md#L78-L88)，不要直接带入 23G90。

## 四、系统卷放在哪里

下面是几种实现各自的限制。所有偏移都从它们各自的 `darwin` 区域开头计算。**这些数字不能直接当作另一台手机的分区表。**

| 检查对象 | 代码与结论 |
| --- | --- |
| 系统卷与临时传输 | C 报告带图形库的系统卷为[4,629,692,416 字节](https://github.com/ClEirayiya/MI10U-ios26/blob/d7ed7c3eb49ef293559cb31c5b78ede7ccd3a3a0f90537cc04be37140a5fc582/docs/cas-ios26-status.md#L49)，超过[单次传输上限](https://github.com/oosexgang/hakios-xnu-kernel/blob/f52ccab49d3ac6e22d2eed7f984e6f76984ef154/darwin/tools/mkimage26.py#L950-L953)334,725,121 字节。只针对这条传输路径。不能据此推断放到闪存就可以启动 |
| U 的常驻菜单 | [ufs-disk-menu-root-blocks.patch](https://github.com/EndermanV/hackios-xnu-kernel-umi/blob/eeb043a4fc41fd995aa87db2543250cc0dbde613/devices/xiaomi-mi-10/experimental/native-usb/patches/ufs-disk-menu-root-blocks.patch#L4-L30)按每块 4096 字节检查 APFS 容器，允许 600,000 至 1,374,208 块，上限约 5.24 GiB。C 的例子仅在数值上符合范围，L 报告的 9.88 GiB 已超过上限 |
| U 的选择记录 | 按公开[flashboot.c 常量](https://github.com/EndermanV/hackios-xnu-kernel-umi/blob/eeb043a4fc41fd995aa87db2543250cc0dbde613/devices/xiaomi-mi-10/loader/flashboot.c#L50-L59)，两个旧载荷槽从第 2,042,368 块开始，状态记录在第 2,091,520 块，约 7.98 GiB。[menu-preference.h](https://github.com/EndermanV/hackios-xnu-kernel-umi/blob/eeb043a4fc41fd995aa87db2543250cc0dbde613/devices/xiaomi-mi-10/experimental/native-usb/tools/menu-preference.h#L1-L18)会访问这条记录。若直接从零放入 9.88 GiB 系统卷，沿用这套布局就会重叠。实际归档里的常量仍需复核 |
| D 的数据区 | [系统工具](https://github.com/oosexgang/hakios-xnu-kernel/blob/f52ccab49d3ac6e22d2eed7f984e6f76984ef154/darwin/tools/darwin-write.py#L49-L52)以第 2,042,368 块为系统边界。[var_store.c](https://github.com/oosexgang/hakios-xnu-kernel/blob/f52ccab49d3ac6e22d2eed7f984e6f76984ef154/init/var_store.c#L64-L68)从 8 GiB 起预留两个 2 GiB 槽。[ufs.c](https://github.com/oosexgang/hakios-xnu-kernel/blob/f52ccab49d3ac6e22d2eed7f984e6f76984ef154/drivers/storage/ufs.c#L82-L94)的同分区数据卷从 12 GiB 开始，另有独立数据分区的处理分支。只看 12 GiB 会漏掉前面的空间 |
| L 的布局 | [文档](https://github.com/luuu20309/k30pro-ios26-port/blob/9020f21808e24717cfff3506981632241d4b81c6/docs/FLASH.md#L7-L13)给系统卷预留前 16 GiB，数据区在后。其[构建脚本](https://github.com/luuu20309/k30pro-ios26-port/blob/9020f21808e24717cfff3506981632241d4b81c6/scripts/build_full_ios26_apfs.py#L19-L20)按 4,194,304 块限制系统大小，上一行注释却写 4,194,308 块。这里使用代码中的大小上限，实际数据位置必须核实 |

### 建议改动

- 先用小型测试卷验证只读挂载、日志和返回 Android，不依赖完整桌面。单独制作完整系统卷的文件清单，在电脑上检查图形资源是否齐全。保留[D 的图形库清单](https://github.com/oosexgang/hakios-xnu-kernel/blob/f52ccab49d3ac6e22d2eed7f984e6f76984ef154/darwin/tools/mkimage26.py#L103-L122)。
- 新建统一布局说明和生成工具。用本机只读记录确认分区、块大小和容量。分别列出系统、辅助卷、旧载荷、选择记录、备份槽和数据区的位置及长度，按半开区间检查重叠和越界。无法确认的区域保持禁写。旧数据不得当成空白区域。
- 同步检查 U 的菜单补丁、`menu-preference.h` 与 D 的 `drivers/storage/ufs.c`、`init/var_store.c`、`darwin/tools/darwin-write.py`。U 给内核发布的[只读设备名为 darwin_root](https://github.com/EndermanV/hackios-xnu-kernel-umi/blob/eeb043a4fc41fd995aa87db2543250cc0dbde613/devices/xiaomi-mi-10/experimental/native-usb/patches/ufs-disk-menu-root-blocks.patch#L35-L40)，而[L 打包器](https://github.com/luuu20309/k30pro-ios26-port/blob/9020f21808e24717cfff3506981632241d4b81c6/scripts/build_boot_img.py#L268-L273)假定 `ufs_darwin`。先核对启动日志里实际发布的名字，再确定挂载对象。
- [U 的块接口](https://github.com/EndermanV/hackios-xnu-kernel-umi/blob/eeb043a4fc41fd995aa87db2543250cc0dbde613/devices/xiaomi-mi-10/loader/loader.c#L1549-L1555)和[D 的块接口](https://github.com/oosexgang/hakios-xnu-kernel/blob/f52ccab49d3ac6e22d2eed7f984e6f76984ef154/arch/arm64/boot/src/block_page.h#L28-L34)都写版本 3，但标志位 2 在 U 表示文件映射，在 D 表示 DSU。应显式区分来源，拒绝不认识的类型。初期只支持已验证的只读路径，不引入文件映射。
- **不要只增大常量。** 如果新布局与任何旧记录相交，应由构建程序拒绝生成常驻包。要先用虚拟分区文件验证中断恢复，再评估具体机器是否有独立空间。仓库不提供分区或写入脚本。

## 五、硬件适配清单

### 1. 触控和按键

[U 的 umi_touch.c](https://github.com/EndermanV/hackios-xnu-kernel-umi/blob/eeb043a4fc41fd995aa87db2543250cc0dbde613/devices/xiaomi-mi-10/overlays/xnu/files/bsd/dev/umi_touch.c#L21-L32)和[C 的 lmi_fts_probe.c](https://github.com/ClEirayiya/MI10U-ios26/blob/d7ed7c3eb49ef293559cb31c5b78ede7ccd3a3a0f90537cc04be37140a5fc582/kernel/bsd/dev/lmi/lmi_fts_probe.c#L49-L87)中，五个引脚依次为 36、37、38、39、69，地址为 `0x49`，FIFO 命令为 `0x86`，坐标上限为 1079 和 2339，最多 10 指。U [检查的芯片 ID](https://github.com/EndermanV/hackios-xnu-kernel-umi/blob/eeb043a4fc41fd995aa87db2543250cc0dbde613/devices/xiaomi-mi-10/overlays/xnu/files/bsd/dev/umi_touch.c#L298-L306)也与 C 对应。L 用的是[FT3518，地址 0x38](https://github.com/luuu20309/k30pro-ios26-port/blob/9020f21808e24717cfff3506981632241d4b81c6/kernel/bsd/dev/lmi/lmi_touch_probe.c#L24-L36)，不能替代这段代码。

- 新增 `drivers/input/umi_touch.c`。以 U 的事件解析为准，对照 C 查看中断、丢包和超时。保留[umi_touch_boost.c](https://github.com/EndermanV/hackios-xnu-kernel-umi/blob/eeb043a4fc41fd995aa87db2543250cc0dbde613/devices/xiaomi-mi-10/overlays/xnu/files/bsd/dev/umi_touch_boost.c#L67-L94)、`umi_rpmh.c` 和[U 的上电顺序](https://github.com/EndermanV/hackios-xnu-kernel-umi/blob/eeb043a4fc41fd995aa87db2543250cc0dbde613/devices/xiaomi-mi-10/overlays/xnu/files/bsd/dev/umi_touch.c#L363-L382)。C [省去了 boost](https://github.com/ClEirayiya/MI10U-ios26/blob/d7ed7c3eb49ef293559cb31c5b78ede7ccd3a3a0f90537cc04be37140a5fc582/kernel/bsd/dev/lmi/lmi_fts_probe.c#L12-L18)，这点不能照搬。D 的[fts.c](https://github.com/oosexgang/hakios-xnu-kernel/blob/f52ccab49d3ac6e22d2eed7f984e6f76984ef154/drivers/input/fts.c#L1-L6)是另一款 SPI 设备，不能按名字复用。
- 将 U 的 `hakios_touch_post` 映射到[D 的 darwin_touch_post](https://github.com/oosexgang/hakios-xnu-kernel/blob/f52ccab49d3ac6e22d2eed7f984e6f76984ef154/include/board/input.h#L11-L13)，转换[触点和按键枚举](https://github.com/oosexgang/hakios-xnu-kernel/blob/f52ccab49d3ac6e22d2eed7f984e6f76984ef154/include/uapi/board/input.h#L18-L38)。坐标只归一化一次。测试四角、双指、连续滑动、丢帧后抬手和休眠唤醒。
- 在 `drivers/board/board.h`、[tools/boards.py](https://github.com/oosexgang/hakios-xnu-kernel/blob/f52ccab49d3ac6e22d2eed7f984e6f76984ef154/tools/boards.py#L201-L207)、`drivers/input/Kconfig`、[drivers/board/drivers.c](https://github.com/oosexgang/hakios-xnu-kernel/blob/f52ccab49d3ac6e22d2eed7f984e6f76984ef154/drivers/board/drivers.c#L27-L65)和[构建文件清单](https://github.com/oosexgang/hakios-xnu-kernel/blob/f52ccab49d3ac6e22d2eed7f984e6f76984ef154/kernel/patches/0001-build.patch#L101-L107)注册驱动。硬件按键先对照[U 的 umi_keys.c](https://github.com/EndermanV/hackios-xnu-kernel-umi/blob/eeb043a4fc41fd995aa87db2543250cc0dbde613/devices/xiaomi-mi-10/overlays/xnu/files/bsd/dev/umi_keys.c#L27-L33)，再给[D 的 buttons.c](https://github.com/oosexgang/hakios-xnu-kernel/blob/f52ccab49d3ac6e22d2eed7f984e6f76984ef154/drivers/input/buttons.c#L619-L631)配置 PON 和音量上键。系统内按键与开机菜单按键要分别验证。

### 2. 显示和 GPU

- 先显示静态测试图。U 的[固件帧缓冲检查](https://github.com/EndermanV/hackios-xnu-kernel-umi/blob/eeb043a4fc41fd995aa87db2543250cc0dbde613/devices/xiaomi-mi-10/loader/loader.c#L4849-L4866)要求 1080 × 2340。L 的打包程序指定 1125 × 2436 是另一层的逻辑画布。按[D 的 MiniIOMobileFramebuffer.cpp](https://github.com/oosexgang/hakios-xnu-kernel/blob/f52ccab49d3ac6e22d2eed7f984e6f76984ef154/drivers/iokit/MiniIOMobileFramebuffer.cpp#L625-L641)分别处理屏幕、画布和每行字节数，确认四角无裁切，再检查触点位置。背光以[U 的 16 至 2047 范围](https://github.com/EndermanV/hackios-xnu-kernel-umi/blob/eeb043a4fc41fd995aa87db2543250cc0dbde613/devices/xiaomi-mi-10/overlays/xnu/files/bsd/dev/hakios.display.c#L65-L67)为参考，先使用软件调光。
- GPU 只选一套初始化流程。用[U 的 A650 分支](https://github.com/EndermanV/hackios-xnu-kernel-umi/blob/eeb043a4fc41fd995aa87db2543250cc0dbde613/devices/xiaomi-mi-10/overlays/xnu/files/bsd/dev/hakios.adreno.c#L477-L505)和 L 的 `adreno650/` 核对参数。C 的[补丁脚本](https://github.com/ClEirayiya/MI10U-ios26/blob/d7ed7c3eb49ef293559cb31c5b78ede7ccd3a3a0f90537cc04be37140a5fc582/patch_adreno_a650.py#L4-L9)针对旧路径 `drivers/board/adreno.c`。D 已拆分为 `drivers/gpu/adreno_profile.h`、`adreno_clock.c`、`adreno_gmu.c` 等，逐项检查对应功能。不要同时启动两套驱动。
- 用户态也要匹配。D 的[a6xx.hpp](https://github.com/oosexgang/hakios-xnu-kernel/blob/f52ccab49d3ac6e22d2eed7f984e6f76984ef154/graphics/arcturus/include/arcturus-engine/a6xx.hpp#L30-L38)仍有 A635 常量，C 在[实验记录](https://github.com/ClEirayiya/MI10U-ios26/blob/d7ed7c3eb49ef293559cb31c5b78ede7ccd3a3a0f90537cc04be37140a5fc582/docs/cas-ios26-status.md#L32-L44)中描述了 A650 修改和图形库缺失。分别验证 GPU 完成绘制、画面正确呈现、桌面保持运行、内置应用可打开。这四项不可互相代替。

### 3. 电池、温控与网络

- 标准版保留 PM8150B 采样逻辑。C 使用[bq28z610](https://github.com/ClEirayiya/MI10U-ios26/blob/d7ed7c3eb49ef293559cb31c5b78ede7ccd3a3a0f90537cc04be37140a5fc582/kernel/bsd/dev/lmi/lmi_battery_cas.c#L1-L10)。U 的[umi_fg_sample](https://github.com/EndermanV/hackios-xnu-kernel-umi/blob/eeb043a4fc41fd995aa87db2543250cc0dbde613/devices/xiaomi-mi-10/overlays/xnu/files/bsd/dev/umi_pm8150b_battery.h#L273-L300)还调用充电限流更新，内部有[寄存器写入](https://github.com/EndermanV/hackios-xnu-kernel-umi/blob/eeb043a4fc41fd995aa87db2543250cc0dbde613/devices/xiaomi-mi-10/overlays/xnu/files/bsd/dev/umi_pm8150b_battery.h#L174-L185)。第一版要将只读测量和控制分离，只接入已确认的测量值，缺失温度不能冒充正常温度。
- L 的[电池样本](https://github.com/luuu20309/k30pro-ios26-port/blob/9020f21808e24717cfff3506981632241d4b81c6/kernel/bsd/dev/lmi/lmi_battery.h#L6-L18)以毫安记录电流，D 的[电池接口](https://github.com/oosexgang/hakios-xnu-kernel/blob/f52ccab49d3ac6e22d2eed7f984e6f76984ef154/include/board/battery.h#L13-L35)用微安，充电为正。U 的 `current_ua` 已是微安。只允许一个数据来源，逐项测试单位、电流方向、断连和过温处理。发热与待机功耗未验证前，禁止长时间运行或改写充电策略。
- Wi-Fi 对照[U 的固件名称映射](https://github.com/EndermanV/hackios-xnu-kernel-umi/blob/eeb043a4fc41fd995aa87db2543250cc0dbde613/devices/xiaomi-mi-10/overlays/xnu/files/bsd/dev/hakios.wifi.c#L4196-L4213)和[L 的固件表](https://github.com/luuu20309/k30pro-ios26-port/blob/9020f21808e24717cfff3506981632241d4b81c6/kernel/bsd/dev/lmi/wifi/lmi_wifi_fw.S#L1-L30)，两边都引用 `bd_j1gl.elf`。先核对本机版本与配套固件，再对照 PCIe、MHI、SMMU 和网络层。D 的[wifi.c](https://github.com/oosexgang/hakios-xnu-kernel/blob/f52ccab49d3ac6e22d2eed7f984e6f76984ef154/drivers/net/wifi.c#L1-L10)面向 WCN6750，需要独立的 QCA6390 后端。不能照搬[L 的固定默认 MAC](https://github.com/luuu20309/k30pro-ios26-port/blob/9020f21808e24717cfff3506981632241d4b81c6/kernel/bsd/dev/lmi/wifi/lmi_wifi_lx.c#L49-L50)。

## 六、如何复核和验收

在本仓库根目录运行，Python 只使用标准库。`sources` 的四个参数依次是 U、L、C、D 的源码根目录。请使用上表提交的干净副本。

```sh
python -m unittest discover -s tests -v
python tools/audit.py size 4629692416
python tools/audit.py sources ../umi ../lmi ../cas ../darwin
```

`size` 输入的是原始系统卷字节数。它只比较边界，不读取镜像、APFS 元数据或手机。`sources` 只读源码，按两个指定头文件的字段建模，并比较 L、C 的 `kernel/`。换版本后需重新审查常量。工具无法判定刷机安全性。

| 里程碑 | 通过条件 | 当前状态 |
| --- | --- | --- |
| 离线配置 | 上游设备表可生成，比较脚本和边界测试可复现 | 已通过 |
| 菜单诊断包 | ARM64 EFI 能编译，拆包内容一致，启动器可解析实际菜单数据 | 第二版验证倒计时和音量下键，第三版验证中文和电源键确认提示 |
| 新内核交接 | 编译目标内核，校验布局，日志可识别 umi，启动错误回菜单 | 各组合通过 [37 组 ARM64 组件模拟测试](xnu-probe.md)，完成[部分链接](common26.md)，尚未编译完整目标内核 |
| 临时启动 | Android 正常进入，iOS 临时运行，超时和受控失败后都能回 Android | 第二版菜单超时后安卓正常开机，未验证 iOS 运行和失败回退 |
| 交互 | 画面完整、触摸准确、温度可信、关屏能唤醒、无异常充电 | 尚未真机测试 |
| 常驻双系统 | 软件模型验证区域互不重叠，已验证恢复方案，两边可多次冷启动并保留各自数据 | 暂不具备条件 |

仍需单独评估音频、相机、通话和移动数据。系统能启动也不能推断 Apple ID、App Store 下载或第三方应用兼容性。
