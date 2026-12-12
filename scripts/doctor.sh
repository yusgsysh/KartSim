#!/usr/bin/env bash
# Report what this machine and this package can do. Changes nothing.
#
#   ./scripts/doctor.sh             # 人看的清单
#   ./scripts/doctor.sh --json      # 给脚本读的 JSON
#   ./scripts/doctor.sh --full      # 顺便校验全部资源容器（慢，约 3.5 GiB）
#
# Exit code 0: 没有阻止使用的问题；1: 有（会指出是安装、CUDA 还是训练被挡住）。
set -u
. "$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)/lib.sh"

json=""
full=""
gate=""
while [ $# -gt 0 ]; do
  case "$1" in
    --json) json="--json"; shift ;;
    --full) full="--full"; shift ;;
    --gate) gate="${2:-any}"; shift 2 ;;
    --gate=*) gate="${1#*=}"; shift ;;
    -h|--help) sed -n '2,12p' "$0"; exit 0 ;;
    *) kart_die "不认识的参数：$1" ;;
  esac
done

gate_args=()
[ -n "$gate" ] && gate_args=(--gate "$gate")

kart_require_host_python
if [ -n "$json" ]; then
  kart_tool doctor --root "$KART_ROOT" --json ${full:+"$full"} "${gate_args[@]}"
  exit $?
fi

kart_head "KartSim 训练环境检查 v$(kart_version)"
kart_note "包目录：$KART_ROOT"
kart_tool doctor --root "$KART_ROOT" ${full:+"$full"} "${gate_args[@]}"
code=$?

kart_say ""
if [ $code -eq 0 ]; then
  kart_ok "这台机器可以跑这个包。"
  if [ ! -d "$KART_ROOT/assets/p3553" ]; then
    kart_warn "游戏资源还没导入，训练暂时跑不了：./scripts/import-resources.sh --mirror /你的/KartSim/mirror"
  else
    case "$(ls -A "$KART_ROOT/assets/p3553" 2>/dev/null | grep -v '^IMPORT.md$' | head -c1)" in
      "") kart_warn "assets/p3553 是空的：先导入游戏资源，训练才能跑。" ;;
    esac
  fi
else
  kart_err "上面标了「错误」的项要先解决；标「警告」的项会降低能力，但不一定挡住训练。"
fi
exit $code
