# 小米 10 的 DriverKit 重编与链接复查

本页保留 DriverKit 阶段的基线。后续[内存映射实验](pmap.md)使用独立目录，保留此处的对象清单不变。

本轮基于[第一轮 XNU 12377.121.6 编译](xnu-native.md)的 RELEASE_ARM64_UMI 实验目录。目标仍是研究 iOS 26.6.2，沿用 16.5 SDK 和 Linux 交叉编译环境。生成器使用 Xcode 26.5。**诊断链接仍失败，没有可启动的内核。** 此次未连接手机。

## 缺口变化

| 链接器列出的来源 | 原来 | 本轮 | 变化 |
| --- | ---: | ---: | ---: |
| 有目标文件引用 | 132 | 129 | 减少 3 |
| 只列出导出清单要求 | 183 | 74 | 减少 109 |
| 总计 | 315 | 203 | 减少 112，新增 0 |

导出清单要求内核向外提供一组接口。补齐这些接口后，调用它们的驱动才有机会正常链接。仍需验证驱动装载、消息收发和硬件行为。以上两行按链接器实际打印的引用分类，不推断所有调用关系。没有删减导出清单，也没有允许链接器忽略缺失符号。

- [GitHub Actions 工作流](../.github/workflows/driverkit.yml) 使用 Xcode 自带的 IIG，根据 Apple 的 [DriverKit](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/iokit/DriverKit/Makefile) 和 [TestServices](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/iokit/Tests/TestServices/Makefile) 规则生成 18 组驱动接口和 1 组测试接口。测试接口按原规则仅在 DEBUG 或 DEVELOPMENT 启用。[Intel 主机](https://github.com/knight-666/umi-ios26-dualboot/actions/runs/52195744683)与 [ARM64 主机](https://github.com/knight-666/umi-ios26-dualboot/actions/runs/52194992874)生成的头文件完全相同，实现文件只差生成器注释中的时间戳。
- [重编工具](../tools/rebuild_driverkit.py) 核对压缩包摘要、文件列表和单文件摘要，复用本次构建的 Clang 参数，重编 129 个 C++ 单元，包括 19 个 IIG 单元。检查编译依赖，避免沿用旧的同名头文件。新 IIG 对象中未发现旧的 `__iig_stub` 符号。
- 启动模块由 LLVM 直接生成 `__mod_term_func` 段，保留静态清理函数，消除对用户态 `__cxa_atexit` 的依赖。[性能统计运行库](../tools/build_profile_runtime.sh) 从 [LLVM 20.1.8 的 compiler-rt](https://github.com/llvm/llvm-project/tree/llvmorg-20.1.8/compiler-rt/lib/profile) 编译 OSKext 所需的缓冲区大小计算和写入函数。未在真机上测试这些函数。
- 本地诊断静态库共 1,002 项。其中 1,001 项来自原构建清单，含重编的 129 项，另加 1 项性能统计运行库。原来缺少的 5 个目标文件仍缺失。静态库不能用于 Fastboot。

## 下一处实际阻塞

203 个未解析符号中，135 个以 `_pmap_` 开头，其中 110 个有目标文件直接引用。另有 19 个 IOUnifiedAddressTranslator 符号、19 个 gen3dart 符号和 30 个其他符号。优先处理内存映射实现及其平台依赖。当前缺少的 `sart.h`、`uat.h` 和四份 AMCC 源文件见[首次记录](xnu-native.md)。恢复常规链接还需解决原工具链和平台库问题。没有验证苹果平台实现能直接用于 SM8250。

## 在同一实验目录复现

1. 先核实[许可与使用范围](../NOTICE.md)，保留[首次构建](xnu-native.md)的 `diagnostic.*/link.log`。上面的两次运行是历史记录。当前 Actions 仅手动检查生成结果，不再上传文件。请勿重跑带上传步骤的旧任务。
2. 只使用有权生成并用于该环境的本地输入。[生成脚本](../tools/generate_driverkit.sh)接收固定版本的 XNU 目录和一个尚不存在的输出目录。重编工具要求本地 ZIP 顶层直接包含 19 个头文件、19 个 `.iig.cpp` 和 `SHA256SUMS`。设置 `IIG_ZIP` 为本地包的绝对路径，`IIG_SHA256` 为在可信生成端记录的 SHA-256。时间戳可能改变摘要。不要公开上传这些文件。
3. 设置 `PROFILE_SRC` 指向上述 compiler-rt 的 lib/profile 目录，`OLD_LOG` 为首次诊断链接日志。LLVM 20 目录还需包含 llvm-link、opt 和 llvm-nm。

```bash
cd "$LAB"
export UMI_ENV
source "$UMI_ENV"
export PATH="$LAB/llvm20/usr/lib/llvm-20/bin:$PATH"
export LD_LIBRARY_PATH="$LAB/llvm20/usr/lib/x86_64-linux-gnu"
bash "$REPO/tools/build_profile_runtime.sh" "$PROFILE_SRC" "$LAB/runtime-v1"
python3 "$REPO/tools/rebuild_driverkit.py" "$IIG_ZIP" "$IIG_SHA256" "$LAB/rebuilt"
UMI_ENV="$UMI_ENV" bash "$REPO/tools/diagnose_umi_link.sh" "$LAB/rebuilt/updated.list"
```

3. 诊断链接返回非零状态。将上一步打印的本次 diagnostic 目录下的 link.log 绝对路径赋给 `NEW_LOG`。仅在链接器确实报告未解析符号时执行下面的比较。工具会核对归档成员，拒绝覆盖已有输出。清单、日志、编译文件和 SDK 均保留在本地。

```bash
python3 "$REPO/tools/link_gaps.py" "$OLD_LOG" "$NEW_LOG" "$LAB/gaps.csv" \
    --filelist "$LAB/rebuilt/updated.list" --archive "$LAB/umi26-driverkit-partial.a"
```
