#!/usr/bin/env bash
# Replay the trusted local project's link with the Theos Mach-O linker.
# Use a local .LDFLAGS from the equivalent build and a fresh inventory.
# The built-in UMI port is incomplete. This is not an installable kernel.
set -eo pipefail
lab=$PWD
: "${UMI_ENV:?Provide the local Linux XNU environment script}"
source "$UMI_ENV"
ld64="$XNUDEPS/host/bin/ld64"
test -x "$ld64"
export XNUDEPS="$lab/deps" XNU_SRC="$lab/release"
export XNU_CLANG_DIR="$lab/llvm20/usr/lib/llvm-20/bin"
export LD_LIBRARY_PATH="$lab/llvm20/usr/lib/x86_64-linux-gnu${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
export PATH="$XNUDEPS/host/bin:$PATH"
export OBJROOT="$XNU_SRC/BUILD/obj" UMI_HOST_PUBLIC="$lab/host-pub.pem"
"$lab/sign_linux_setup.py" --verify-all
cd "$OBJROOT/RELEASE_ARM64_UMI"
list=${1:-"$lab/available.txt"}
test -s "$list" && test -s .LDFLAGS || exit 1
grep -q '/pexpert/RELEASE/umi26_board.o$' "$list"
grep -q '/pexpert/RELEASE/umi26_early.o$' "$list"
read -r -a flags < <(tr -d '\0' <.LDFLAGS)
[[ ${flags[0]} == xnu-clang++ ]] || exit 1
args=()
for arg in "${flags[@]:1}"; do
    case "$arg" in
        -Wl,-force_load,/System/Library/KernelSupport/libUMI.os.RELEASE.a|-lcc_kext)
            echo "Unavailable in the lab: $arg" >&2 ;;
        *) args+=("$arg") ;;
    esac
done
# Do not relax undefined-symbol errors, synthesize implementations or edit the binary.
out=$(mktemp -d "$lab/diagnostic.XXXXXXXX")
echo "Local linker diagnostics in $out"
rc=0
xnu-clang++ "${args[@]}" -filelist "$list" lastkerneldataconst.o lastkernelconstructor.o \
    nonlto.o version.o -o "$out/link-test" -lfirehose_kernel -lpthread_kext \
    --ld-path="$ld64" >"$out/link.log" 2>&1 || rc=$?
if grep -q '^Undefined symbols for architecture arm64:' "$out/link.log"; then
    sed -n 's/^  "\(.*\)", referenced from:$/\1/p' "$out/link.log" | LC_ALL=C sort -u >"$out/missing.txt"
    wc -l "$out/missing.txt"
fi
tail -3 "$out/link.log"
exit "$rc"
