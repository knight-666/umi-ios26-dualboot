# 在虚拟机里从两张 APFS 测试盘读文件

**实验 XNU 可以在八核 QEMU 里通过私有挂载点读出合成 APFS 文件。** 这项实验回答的是内核能不能根据盘上的目录记录和文件位置取回正确的字节。小米 10 真机还没有运行这份存储测试。没有加载 iOS 系统卷，也没有运行系统进程。

## 为什么要换两张盘

两份文件内容一样，都由 A 到 Z 重复填满 5,000 字节。第二张盘多放了一个内容完全不同的文件。两张盘都由[小米 10 参考项目的工具](https://github.com/JopangJovan/hackios-xnu-kernel-umi/blob/30cc789da2fab3bce00bdcc8b9d016ae9df4f9d7/tools/apfs/mkapfs.py)在电脑上从空目录生成。没有导入苹果文件或手机分区。

| 测试盘 | 内核要找的路径 | 文件系统树记录数 | 文件数据所在的块 |
| --- | --- | ---: | --- |
| 单文件 | `/BOOT/UMI26.TXT` | 10 | 91、92 |
| 双文件 | `/SYS/INIT` | 14 | 92、93 |

双文件盘的第 91 块属于 `/SYS/ALPHA.TXT`，里面是 4,096 个 X。目录项里 INIT 排在 ALPHA 前面，文件节点的编号顺序恰好相反。[读取器](../kernel/umi26_apfs.h)按父目录和名称找到记录，用对象编号寻找对应的文件节点，再从文件数据区间记录中取得块号。文件名只由测试用例指定。把 INIT 当成可执行程序没有意义，它只是测试数据。

## 在 XNU 中验证了什么

1. [块设备](../kernel/umi26_block.c)只读，容量 4 MiB。每块 4,096 字节，和 CPU 的 16 KiB 内存页分开计算。两张盘在块 93 之后都是零。[构建工具](../tools/build_umi_platform.py)检查固定的整盘摘要和空白尾部，只在临时目录生成有效前缀，后续空白块由[内存盘](../kernel/umi26_ramdisk.h)补零。这样不会挤占启动参数或设备树空间。
2. [挂载测试](../kernel/umi26_vfs.h)用 XNU 的 `vfs_op_init` 确定操作表索引，经 [VFS_MOUNT](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/bsd/vfs/kpi_vfs.c) 调用自写的只读适配代码。核对容器、检查点、临时对象、两级对象映射、卷和文件系统树。检查头部、对象编号、事务号、校验和及地址范围。使用的[磁盘格式说明](https://developer.apple.com/support/downloads/Apple-File-System-Reference.pdf)来自 Apple。
3. 先查不存在的路径，确认找错目录或文件名都会失败。随后通过 `VFS_ROOT` 和 `VNOP_LOOKUP` 逐级找到目标。三次 `VNOP_READ` 分别取得 4,090、910、0 字节。第二次跨块，且请求量比剩余内容多 16 字节。XNU 的 `uiomove` 只搬运有效内容。另一个工作线程检查全部字节和两侧保护区。
4. 经 `VFS_UNMOUNT` 解除关联后，原挂载点不再能返回根目录。再关闭设备、删除内部设备节点并注销设备。电脑通过[指令跟踪](../tests/umi26_tcg_m17.c)和[结果检查](../tools/probe_efi_m12.py)交叉验证工作线程、接口调用顺序和每次块请求的完成情况。

两张盘分别用 direct 和 combined 链接，各执行以下三个场景。12 次 APFS 测试和 6 次 FAT12 测试均通过。故障场景只有在指定的读取次数停止并保持输出缓冲区不变才通过。

| 场景 | 状态 | 完成块请求 | 从盘读取的字节 | 交付的文件字节 |
| --- | ---: | ---: | ---: | ---: |
| 正常读取 | 0 | 21 | 86,016 | 5,000 |
| 检查点映射损坏 | 14 | 2 | 8,192 | 0 |
| 文件系统树损坏 | 14 | 19 | 77,824 | 0 |

正常场景观察到一次挂载、四次取根目录（含卸载后检查）、五次分量查找、三次读文件、两次数据搬运和一次卸载。两种错误在挂载时就被拒绝，没有执行文件读取。每个场景只在第一轮读盘，后续轮次继续测调度，不能把 600 轮调度当作 600 次读盘。

## 电脑上的独立核对

- [主机 C 测试](../tests/umi26_apfs.c)与内核使用同一份读取代码。对第一张盘逐次模拟 21 处传输失败，检查 19 个元数据块损坏、13 个校验和正确但字段非法的样本。第二张盘依次读 INIT、ALPHA、INIT，检查不同文件间的缓存切换。
- [Python 检查器](../tools/inspect_apfs.py)独立解析普通文件中的原始容器。默认到根目录节点为止。可用下方参数核对测试文件。它也检查了由 [apfsprogs](https://github.com/linux-apfs/apfsprogs/tree/8f8365d7de58ad7f56f59d991ed77240fcf61f88/mkapfs) 生成的 128 MiB 和 512 MiB 空卷的根节点。这两份空卷没有交给 XNU。另用[独立读取工具](https://github.com/JopangJovan/hackios-xnu-kernel-umi/blob/30cc789da2fab3bce00bdcc8b9d016ae9df4f9d7/tools/apfs/apfs-tool.c)核对了两张测试盘的文件内容。
- 与 [FAT12 测试](umi-volume-probe.md)共用相同的设备注册、挂载分发、路径分解、数据交付和卸载代码。参考了[标准版和 10S 的不同实现](umi-storage-roadmap.md)，没有将它们的驱动或生成物上传至此仓库。

## 怎样复测

在 Linux 的项目目录执行。令 `MKAPFS` 指向上文链接的已审阅版本 `mkapfs.py` 的绝对路径。输出文件名会影响生成的卷标识符，保留两个 `probe.apfs` 的文件名。

```sh
work=$(mktemp -d)
export UMI26_TEST_APFS="$work/one/probe.apfs"
export UMI26_TEST_APFS_ALT="$work/two/probe.apfs"
(
    set -e
    umask 022
    cd "$work"
    mkdir -p one/root/BOOT two/root/SYS
    python3 - <<'PY'
from pathlib import Path
data = bytes(65 + i % 26 for i in range(5000))
Path("one/root/BOOT/UMI26.TXT").write_bytes(data)
Path("two/root/SYS/ALPHA.TXT").write_bytes(b"X" * 4096)
Path("two/root/SYS/INIT").write_bytes(data)
PY
    for layout in one two; do
        (cd "$layout" && python3 "$MKAPFS" -o probe.apfs TEST=root)
    done
)
python3 tools/inspect_apfs.py "$UMI26_TEST_APFS" --check-umi
python3 tools/inspect_apfs.py "$UMI26_TEST_APFS_ALT" --check-alternate
python3 -m unittest discover -s tests
```

沿用[独立链接环境](ram-paired.md)。分别在两个新目录中构建，给平台构建命令添加 `--paired --m18 --volume-probe --apfs-fixture "$UMI26_TEST_APFS"`，第二次换成 `"$UMI26_TEST_APFS_ALT"`。每次链接后将 `APFS_PAIR` 指向对应的 `report/standalone`。跟踪要求 QEMU 8.2。

```sh
for name in direct combined; do
    python3 tools/probe_efi_m12.py --umi "$UMI" --firmware "$QEMU_EFI" \
        --kernel "$APFS_PAIR/$name.macho" --m18 --volume-probe --apfs --trace-workers
done
```

## 三级文件树

在电脑上用同一生成工具创建更大的合成盘。20 个不同父目录下各有一个同名的 `DATA` 目录，每个目录有 100 个文件。文件名和内容包含序号，读到另一个目录的文件也能发现。以下命令接着上文执行，保持 `tree.apfs` 这个文件名。

```sh
export UMI26_TEST_APFS_TREE="$work/large/tree.apfs"
(
    set -e
    umask 022
    mkdir "$work/large"
    cd "$work/large"
    python3 - <<'PY'
from pathlib import Path
for i in range(2000):
    p = Path("root") / f"D{i // 100:02d}" / "DATA" / f"F{i:04d}.TXT"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(f"file {i:04d}\n".encode("ascii") * 450)
PY
    python3 "$MKAPFS" -o tree.apfs TEST=root
)
python3 tools/inspect_apfs.py "$UMI26_TEST_APFS_TREE" --check-tree
python3 -m unittest discover -s tests -p 'test_apfs*.py'
```

这张盘有 4,522 个 4 KiB 块。卷对象映射有两层，文件系统树有三层、155 个节点和 8,084 条叶记录。电脑端顺着目录查找并逐字节核对了 2,000 个文件，共 9,000,000 字节。另用上文的独立读取工具抽查序号 0、99、100、759、1500 和 1999，内容一致。

解析器根据 [Apple 的 B 树格式说明](https://developer.apple.com/support/downloads/Apple-File-System-Reference.pdf)分别处理根节点和子节点，先查对象映射再定位文件树。对支持的多层布局，逐层核对分支首键、键顺序、事务号、记录范围、节点和叶记录总数。限制为每棵树最多 8 层、4,096 个节点和 131,072 条叶记录，单次打开最多读取 64 MiB。[测试](../tests/test_apfs_multilevel.py)覆盖重复或越界的子节点、损坏的校验和、分支顺序和层级错误，以及父目录错误的同名路径。该工具没有验证启动所需的系统卷认证。

## 距离正常启动还缺什么

内核侧仅接受固定布局的合成盘。除原来的两张单层小盘外，[三级树的内核测试](umi-apfs-tree.md)也已读完全部 2,000 个文件。只处理未加密、未密封、没有压缩的测试布局。电脑端识别更多布局不代表内核也支持。元数据校验也不能代替系统信任验证。

上面的私有挂载测试由测试代码拆分路径。后续[独立的根挂载测试](umi-bsd-root.md)已在虚拟机里通过 `vfs_mountroot` 挂载小盘，由系统分配节点并用 `namei` 解析路径。两者都发生在 `bsd_init` 之前。还需完成[信任服务](ram-trust.md)、正常 BSD 初始化和全局根目录交接。本实验没有验证手机的真实闪存、iOS 系统卷或用户态启动。
