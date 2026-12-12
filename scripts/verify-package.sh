#!/usr/bin/env bash
# Check that this package is complete and unmodified. No network, no writes.
#
#   ./scripts/verify-package.sh              # 按 manifests/SHA256SUMS 校验
#   ./scripts/verify-package.sh --extra      # 另外列出清单外的文件
#   ./scripts/verify-package.sh --quiet      # 只报结论
#
# Exit code 0: 包完整；1: 有文件缺失或被改动。
set -u
. "$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)/lib.sh"

quiet=""
extra=""
for argument in "$@"; do
  case "$argument" in
    --quiet|-q) quiet="--quiet" ;;
    --extra) extra="--extra" ;;
    -h|--help) sed -n '2,10p' "$0"; exit 0 ;;
    *) kart_die "不认识的参数：$argument" ;;
  esac
done

kart_head "校验 KartSim 训练包 v$(kart_version)"
kart_require_host_python
kart_note "包目录：$KART_ROOT"

if [ ! -f "$KART_MANIFESTS/SHA256SUMS" ]; then
  kart_die "没有 manifests/SHA256SUMS：这不是一个完整的发布包（或者被解压坏了）。"
fi

# shellcheck disable=SC2086
kart_tool verify --root "$KART_ROOT" ${quiet:+"$quiet"} ${extra:+"$extra"}
code=$?
if [ $code -ne 0 ]; then
  kart_err "校验没有通过。请重新下载 ZIP，或用 GitHub Release 里的 .sha256 核对下载是否完整。"
  exit $code
fi
kart_ok "包完整（版本 $(kart_version)）"
