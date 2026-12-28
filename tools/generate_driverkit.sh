#!/usr/bin/env bash
# Mirror the XNU DriverKit and TestServices generation rules with Xcode's IIG.
set -euo pipefail
src=$(cd "${1:?XNU checkout required}" && pwd)
dest=${2:?new output directory required}
test "$(git -C "$src" rev-parse HEAD)" = ac9718fb1af618d5ce8678d0dc6e8a58f252216f
if [[ -d /Applications/Xcode_26.5.app ]]; then
    export DEVELOPER_DIR=/Applications/Xcode_26.5.app/Contents/Developer
fi
xcodebuild -version
iig=$(xcrun --find iig)
sdk=$(xcrun --sdk macosx --show-sdk-path)
echo "$iig using $sdk"
test ! -e "$dest"
mkdir -p "$dest"
dest=$(cd "$dest" && pwd)
cd "$src"
for def in iokit/DriverKit/*.iig iokit/Tests/TestServices/TestDextRematch.iig; do
    name=$(basename "$def" .iig)
    echo "Generating $name"
    hdr="$dest/$name.h"
    impl="$dest/$name.iig.cpp"
    flags=(--def "$def" --header "$hdr" --impl "$impl")
    if [[ "$name" != TestDextRematch ]]; then
        flags+=(--framework-name DriverKit)
    fi
    "$iig" "${flags[@]}" -- -Iiokit -Iosfmk -Ibsd -IEXTERNAL_HEADERS \
        -isysroot "$sdk" -target arm64-apple-macos26.0 -x c++ -std=gnu++2b -D__IIG=1 -DDRIVERKIT_PRIVATE=1 \
        -DPRIVATE_WIFI_ONLY=1 -DXNU_PLATFORM_iPhoneOS
    test -s "$hdr" && test -s "$impl" || exit 1
    if [[ "$name" == TestDextRematch ]]; then
        { echo '#if DEBUG || DEVELOPMENT'; cat "$impl"; echo; echo '#endif'; } > "$impl.tmp"
        mv "$impl.tmp" "$impl"
    fi
done
cd "$dest"
test "$(find . -name '*.iig.cpp' | wc -l | tr -d ' ')" = 19
shasum -a 256 *.h *.iig.cpp > SHA256SUMS
wc -l *.iig.cpp
