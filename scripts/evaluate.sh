#!/usr/bin/env bash
# Time a saved model on its track. Standalone: no training, no browser, no network.
#
#   ./scripts/evaluate.sh --checkpoint kart-train/webclone/rl/runs/my-run/best.pt
#   ./scripts/evaluate.sh --checkpoint best.pt --races 5
#   ./scripts/evaluate.sh --checkpoint best.pt --map village_R01 --kart 1587
#
# 地图、车型、模式、速度版本、决策频率都从 checkpoint 里读，保证和训练时一致；
# 命令行给的值会覆盖它。结果打印成 RESULT 行，同时存进新的 runs/eval-* 目录。
set -u
. "$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)/lib.sh"

CHECKPOINT=""
MAP=""
RACES=""
NAME=""
PASSTHROUGH=()
while [ $# -gt 0 ]; do
  case "$1" in
    --checkpoint) CHECKPOINT="${2:-}"; shift 2 ;;
    --checkpoint=*) CHECKPOINT="${1#*=}"; shift ;;
    --map) MAP="${2:-}"; shift 2 ;;
    --map=*) MAP="${1#*=}"; shift ;;
    --races) RACES="${2:-}"; shift 2 ;;
    --races=*) RACES="${1#*=}"; shift ;;
    --name) NAME="${2:-}"; shift 2 ;;
    --name=*) NAME="${1#*=}"; shift ;;
    -h|--help) sed -n '2,12p' "$0"; exit 0 ;;
    *) PASSTHROUGH+=("$1"); shift ;;
  esac
done

[ -n "$CHECKPOINT" ] || kart_die "要给 --checkpoint PATH（训练目录里的 best.pt 或 last.pt）。"
[ -f "$CHECKPOINT" ] || kart_die "找不到 checkpoint：$CHECKPOINT"
# train.py runs from kart-train/webclone/rl, so a relative path given here would
# be resolved against that folder instead of where the user typed it.
CHECKPOINT="$(CDPATH= cd -- "$(dirname -- "$CHECKPOINT")" && pwd)/$(basename -- "$CHECKPOINT")"
kart_require_venv
kart_use_node || kart_die "没有 Node.js 运行时。"

# Read the training settings out of the checkpoint with the venv's own torch.
plan="$(kart_tool_venv evaluate-plan --checkpoint "$CHECKPOINT" 2>/dev/null || true)"
if [ -z "$plan" ]; then
  [ -n "$MAP" ] || kart_die "checkpoint 里读不到地图，请用 --map 指定。"
  plan='{}'
fi

read_field() {
  "$KART_VENV_PY" - "$plan" "$1" <<'PY'
import json, sys
value = json.loads(sys.argv[1] or "{}").get(sys.argv[2])
if value is None:
    print("")
elif isinstance(value, bool):
    print("1" if value else "0")
else:
    print(value)
PY
}

[ -n "$MAP" ] || MAP="$(read_field map)"
[ -n "$MAP" ] || kart_die "checkpoint 里没有地图编号，请用 --map 指定。"

ARGS=(--race --init "$CHECKPOINT" --map "$MAP")
for field in kart kart_build mode speed_version speed_tier repeat laps steer_choices; do
  value="$(read_field "$field")"
  [ -n "$value" ] || continue
  flag="--${field//_/-}"
  ARGS+=("$flag" "$value")
done
drift="$(read_field finish_drift_guard)"
case "$drift" in
  1) ARGS+=(--finish-drift-guard) ;;
  0) ARGS+=(--no-finish-drift-guard) ;;
esac
[ -n "$RACES" ] && ARGS+=(--races "$RACES")
if [ -n "$NAME" ]; then ARGS+=(--name "$NAME"); else ARGS+=(--name "eval-${MAP}-$(date -u +%Y%m%d-%H%M%S)"); fi

kart_head "单独评测"
kart_note "checkpoint：$CHECKPOINT"
kart_note "地图：$MAP"
kart_say ""

cd "$KART_ROOT/kart-train/webclone/rl" || kart_die "找不到 rl 目录"
log="$(mktemp)"
"$KART_VENV_PY" -u train.py "${ARGS[@]}" "${PASSTHROUGH[@]}" 2>&1 | tee "$log"
code=${PIPESTATUS[0]}

kart_say ""
if [ $code -ne 0 ]; then
  kart_err "评测进程退出码 $code（完整输出见上面）。"
  exit $code
fi
finished="$(grep -c 'RESULT .*outcome=finished' "$log" || true)"
if [ "${finished:-0}" -gt 0 ]; then
  kart_ok "完赛 $(grep -o 'time=[0-9.]* s' "$log" | head -n 1 | sed 's/time=//; s/ s//') 秒"
else
  kart_warn "没有完赛（RESULT 行里 outcome 不是 finished）：模型还不会跑这张图，或者圈数/车型不一致。"
fi
