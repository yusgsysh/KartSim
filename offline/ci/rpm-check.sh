#!/usr/bin/env bash
# Prove the C++ engine needs nothing beyond the Fedora base system.
# Runs INSIDE a clean, network-less Fedora container with the binary mounted at /d.
#
#   docker run --rm --network none -v "$PWD/dist:/d:ro" -v "$PWD/offline/ci:/ci:ro" \
#     fedora:42 bash /ci/rpm-check.sh
#
# Artifacts lose the executable bit, so the binary is copied and chmod'ed first.
set -euo pipefail

SOURCE="${BINARY:-/d/kart-native-env}"
BINARY="/tmp/kart-native-env"
cp "$SOURCE" "$BINARY"
chmod 755 "$BINARY"

echo "== ldd =="
OUTPUT="$(ldd "$BINARY" 2>&1 || true)"
printf '%s\n' "$OUTPUT"
if ! printf '%s\n' "$OUTPUT" | grep -q 'libc\.so\.6'; then
  echo "结果：ldd 没有给出可用的输出，无法判断依赖"
  exit 1
fi

echo
echo "== 每个动态库由哪个软件包提供 =="
missing=0
while IFS= read -r line; do
  case "$line" in
    *"=> not found"*) echo "缺失：$line"; missing=1 ;;
    *"=> /"*)
      path="$(printf '%s' "$line" | sed -e 's/.*=> //' -e 's/ (0x.*//')"
      name="$(printf '%s' "$line" | sed -e 's/ (0x.*//' -e 's/^[[:space:]]*//' -e 's/ =>.*//')"
      package="$(rpm -qf "$path" 2>/dev/null | sed -n '1p' || true)"
      printf '%-24s %-46s %s\n' "$name" "$path" "${package:-未登记}"
      ;;
    /*)
      path="$(printf '%s' "$line" | sed -e 's/ (0x.*//')"
      package="$(rpm -qf "$path" 2>/dev/null | sed -n '1p' || true)"
      printf '%-24s %-46s %s\n' "$(basename "$path")" "$path" "${package:-未登记}"
      ;;
  esac
done <<< "$OUTPUT"

echo
echo "== 工具链（干净的基础镜像里可能没有编译器，这是正常的）=="
if command -v gcc >/dev/null 2>&1; then
  gcc --version | sed -n '1p'
else
  echo "gcc: 基础镜像未安装"
fi
ldd --version | sed -n '1p'

if [ "$missing" -eq 1 ]; then
  echo "结果：缺库"
  exit 1
fi
echo "结果：只依赖 Fedora 基本系统"
