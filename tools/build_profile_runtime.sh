#!/usr/bin/env bash
# Build only the two freestanding Darwin profile buffer APIs used by OSKext.
# No host filesystem, dynamic loader, or userspace profile initialization.
set -euo pipefail
src=$(cd "${1:?compiler-rt/lib/profile from llvmorg-20.1.8}" && pwd)
out=${2:?new output directory}
: "${XNU_SDK_PATH:?set the lab SDK path}"
test ! -e "$out"
mkdir "$out"
cd "$out"
for f in InstrProfiling{,Buffer,VersionVar,Writer,PlatformDarwin}.c InstrProfiling{,Internal,Port,Util}.h; do
    cp "$src/$f" .
done
sha256sum -c - <<'HASHES'
75f4245ca62a00fe23367213263692d9b869cea0ac4cdfd85eeeb9946a591c29  InstrProfiling.c
fcaa61efef7446e56d975296afb66ddb9c65d160256378cc0bc424e608beb082  InstrProfiling.h
14dd9d5c733f67f84fef8c6c94b8c1299b5b6bc15e8e30d1c8946fe9a9538094  InstrProfilingBuffer.c
bb929158a59c74493819e57c3b0705df25297bb790348ad5ef85e13ea7bbe375  InstrProfilingInternal.h
660586502acf6eba1c79fb250a2902501e6af94cc0688fbe993aa04045a3602a  InstrProfilingPlatformDarwin.c
1131ba8b050738cd6cd42d8b0b75e56df627b80282e2c48f1051305d5d8f9be2  InstrProfilingPort.h
f58533ee41653dfb4db52818727be129a605dd345b46d225d964d53b9e42d112  InstrProfilingUtil.h
f13fe99b4a6cc607599569a4273013c69af24e68249203bf9d46f44930dbc525  InstrProfilingVersionVar.c
3da13298112214a15cdd1f8fb82f98b32e12b05f21b156067a2445e402e5f8f8  InstrProfilingWriter.c
HASHES
args=(-target arm64-apple-ios16.5 -isysroot "$XNU_SDK_PATH" -ffreestanding
      -fstack-protector-strong -mgeneral-regs-only -mno-red-zone -march=armv8.2-a
      -O2 -fno-common -fvisibility=hidden)
files=()
for name in InstrProfiling{,Buffer,VersionVar,Writer,PlatformDarwin}; do
    clang "${args[@]}" -emit-llvm -c "$name.c" -o "$name.bc"
    files+=("$name.bc")
done
llvm-link "${files[@]}" -o linked.bc
opt -passes='internalize,globaldce,default<O2>,globaldce' \
    -internalize-public-api-list=__llvm_profile_get_size_for_buffer_internal,__llvm_profile_write_buffer_internal \
    linked.bc -o profile.bc
clang "${args[@]}" -c profile.bc -o profile.o
llvm-nm -g profile.o
