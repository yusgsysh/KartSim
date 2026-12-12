#!/usr/bin/env bash
# Join the split parts of the CUDA wheel archive (GitHub caps a release asset at 2 GiB,
# and cu128 torch plus its nvidia-* packages are larger than that).
#
#   cat kartsim-wheels-cuda128-*.part > wheels.zip
#   ./scripts/join-wheels.sh                     # 自动找当前目录里的 *part 文件
#   ./scripts/join-wheels.sh --dir ~/Downloads --out /tmp/wheels.zip
#
# 解开后把 *.whl 放进 offline/python-wheels/，再运行 install-offline.sh。
set -u
. "$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)/lib.sh"

dir="."
out="wheels-cuda128.zip"
while [ $# -gt 0 ]; do
  case "$1" in
    --dir) dir="${2:-}"; shift 2 ;;
    --dir=*) dir="${1#*=}"; shift ;;
    --out) out="${2:-}"; shift 2 ;;
    --out=*) out="${1#*=}"; shift ;;
    -h|--help) sed -n '2,11p' "$0"; exit 0 ;;
    *) kart_die "不认识的参数：$1" ;;
  esac
done

parts=()
while IFS= read -r path; do parts+=("$path"); done < <(ls -1 "$dir" 2>/dev/null | grep -E '\.zip\.part[0-9]+$' | sort)
if [ ${#parts[@]} -eq 0 ]; then
  while IFS= read -r path; do parts+=("$path"); done < <(ls -1 "$dir" 2>/dev/null | grep -E '^kartsim-wheels.*\.z[0-9]+$' | sort)
fi
[ ${#parts[@]} -gt 0 ] || kart_die "$dir 里没有 *part* 文件。"

kart_head "合并 ${#parts[@]} 个分卷"
: > "$out"
for part in "${parts[@]}"; do
  kart_note "追加 $part"
  cat "$dir/$part" >> "$out" || kart_die "读取 $part 失败。"
done
kart_ok "已生成 $out（$(du -h "$out" | cut -f1)）"

if command -v sha256sum >/dev/null 2>&1; then
  kart_say "  下方是它的 sha256；和 Release 页面上的值核对一下："
  kart_say "  $(sha256sum "$out" | cut -d' ' -f1)  $(basename "$out")"
fi

kart_say ""
kart_say "下一步（CPU 与 CUDA 的 wheel 分开放，不能混）："
kart_say "  unzip -q $out -d /tmp/kartsim-wheels"
kart_say "  mkdir -p $KART_ROOT/offline/python-wheels-cuda"
kart_say "  mv /tmp/kartsim-wheels/*.whl $KART_ROOT/offline/python-wheels-cuda/"
kart_say "  ./scripts/install-offline.sh --cuda"
kart_say ""
kart_say "说明：offline/python-wheels/ 里是 CPU 版的 torch，CUDA 版放在"
kart_say "offline/python-wheels-cuda/；安装器按 --cuda / 有没有显卡自动选。"
