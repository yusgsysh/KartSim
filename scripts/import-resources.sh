#!/usr/bin/env bash
# Point the package at the game resources you already have.
#
# 版权原因，这个包里没有游戏资源容器（p3553 那 3.5 GiB）。训练要读它们，
# 所以第一次使用前把包指到你自己的 KartSim 检出（或者已经下好的 p3553 目录）：
#
#   ./scripts/import-resources.sh --mirror ~/KartSim/mirror
#   ./scripts/import-resources.sh --mirror ~/KartSim/mirror --full     # 校验全部 1930 个
#   ./scripts/import-resources.sh --check                              # 只检查已经链接的
#   ./scripts/import-resources.sh --mirror DIR --copy                  # 复制而不是链接
#
# 这一步不需要联网。脚本会检查每个容器的 sha256 是否与 manifests/asset-manifest.json
# 一致，并识别「git lfs 指针当成了资源」这种最常见的错误。
set -u
. "$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)/lib.sh"

mirror=""
full=""
copy=""
check=""
while [ $# -gt 0 ]; do
  case "$1" in
    --mirror) mirror="${2:-}"; [ -n "$mirror" ] || kart_die "--mirror 后面要给目录"; shift 2 ;;
    --mirror=*) mirror="${1#*=}"; shift ;;
    --full) full="--full"; shift ;;
    --copy) copy="--copy"; shift ;;
    --check) check="--check"; shift ;;
    -h|--help) sed -n '2,16p' "$0"; exit 0 ;;
    *) kart_die "不认识的参数：$1" ;;
  esac
done

kart_head "导入游戏资源"
kart_require_host_python
# shellcheck disable=SC2086
kart_tool resources --root "$KART_ROOT" \
  ${mirror:+--mirror "$mirror"} ${full:+"$full"} ${copy:+"$copy"} ${check:+"$check"}
code=$?
[ $code -eq 0 ] || exit $code

kart_say ""
kart_ok "资源就位。接下来：./scripts/install-offline.sh"
kart_say "  资源目录：$KART_ROOT/assets/p3553  →  $(readlink -f "$KART_ROOT/assets/p3553" 2>/dev/null || echo '（未链接）')"
