#!/usr/bin/env bash
# Run inside a dedicated Linux build lab, after preparing release/.
set -eo pipefail
lab=$PWD
: "${UMI_ENV:?Provide the local Linux XNU environment script}"
source "$UMI_ENV"
cd "$lab/release"
export XNU_SRC=$PWD XNUDEPS="$lab/deps" OBJROOT="$PWD/BUILD/obj"
export PATH="$XNUDEPS/host/bin:$PATH"
export XNU_CLANG_DIR="$lab/llvm20/usr/lib/llvm-20/bin"
export LD_LIBRARY_PATH="$lab/llvm20/usr/lib/x86_64-linux-gnu${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
export UMI_HOST_PRIVATE="$lab/host-key.pem" UMI_HOST_PUBLIC="$lab/host-pub.pem"
test -x "$XNU_CLANG_DIR/clang" && test -d "$XNU_PLATFORM_PATH" || exit 1
if [[ -d "$OBJROOT/SETUP" ]]; then
    "$lab/sign_linux_setup.py" --verify-all
fi
rc=0
make -j6 -k \
    HOST_CODESIGN="$lab/sign_linux_setup.py" \
    SHELL=/bin/bash \
    SYSCTL_HW_LOGICALCPU=8 \
    SYSCTL_HW_PHYSICALCPU=4 \
    MEMORY_SIZE=8589934592 \
    KERNEL_BUILDS_IN_PARALLEL=1 \
    MAKEJOBS=-j6 \
    XCRUN=xcrun \
    SDKROOT=iphoneos \
    PLATFORMPATH="$XNU_PLATFORM_PATH" \
    ARCH_CONFIGS=ARM64 \
    MACHINE_CONFIGS=UMI \
    SUPPORTED_ARM64_MACHINE_CONFIGS=UMI \
    MACHINE_FLAGS_ARM64_UMI="-DARM64_BOARD_CONFIG_UMI -march=armv8.2-a" \
    KERNEL_CONFIGS=RELEASE \
    RC_DARWIN_KERNEL_VERSION=12377.121.6 \
    ARCH_STRING_FOR_CURRENT_MACHINE_CONFIG=arm64 \
    BUILD_LTO=0 \
    DO_CTFMERGE=0 \
    BUILD_DSYM=0 \
    BUILD_WERROR=0 \
    PLUTIL=plutil \
    HOST_CC="clang -include $XNUDEPS/hostinc/hostcompat.h -I$XNUDEPS/hostinc -Wno-unused-command-line-argument -Wno-error=implicit-function-declaration" \
    HOST_FLEX=flex \
    HOST_BISON=bison \
    HOST_GM4=m4 \
    CC=xnu-clang \
    CXX=xnu-clang++ \
    IIG=$XNUDEPS/host/bin/iig \
    LOGCOLORS=n || rc=$?
"$lab/sign_linux_setup.py" --verify-all
exit "$rc"
