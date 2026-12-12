#!/usr/bin/env bash
# Train with the PPO trainer that ships with KartSim. No browser, no network.
#
#   ./scripts/train.sh --config configs/ppo.yaml
#   ./scripts/train.sh --config configs/ppo.yaml --name my-run --hours 0.05
#   ./scripts/train.sh --config configs/ppo.yaml --name my-run --resume    # 断点续训
#   ./scripts/train.sh --list-maps                                        # 可训练的地图
#   ./scripts/train.sh --dry-run                                          # 只看命令行
#
# 参数表里没有的都会原样交给 kart-train/webclone/rl/train.py，所以上游的
# 任何选项都能用，例如 --engine native、--workers 4、--seed 7。
set -u
. "$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)/lib.sh"

CONFIG="$KART_ROOT/configs/ppo.yaml"
NAME=""
DRY=0
LIST=0
PASSTHROUGH=()
while [ $# -gt 0 ]; do
  case "$1" in
    --config) CONFIG="${2:-}"; shift 2 ;;
    --config=*) CONFIG="${1#*=}"; shift ;;
    --name) NAME="${2:-}"; shift 2 ;;
    --name=*) NAME="${1#*=}"; shift ;;
    --dry-run) DRY=1; shift ;;
    --list-maps) LIST=1; shift ;;
    -h|--help) sed -n '2,14p' "$0"; exit 0 ;;
    *) PASSTHROUGH+=("$1"); shift ;;
  esac
done

kart_require_host_python

if [ $LIST -eq 1 ]; then
  "$KART_HOST_PYTHON" - "$KART_ROOT/kart-train/webclone/rl/maps.json" <<'PY'
import json, sys
maps = json.load(open(sys.argv[1], encoding="utf-8"))
trainable = [entry for entry in maps if entry.get("trainable")]
trainable.sort(key=lambda entry: entry.get("track", ""))
print(f"可训练地图 {len(trainable)} 张（maps.json 共 {len(maps)} 张）：")
for entry in trainable:
    print(f"  {entry['track']:<16} {entry.get('name', '')}  圈数 {entry.get('laps', '?')}")
PY
  exit 0
fi

[ -f "$CONFIG" ] || kart_die "没有配置文件：$CONFIG"
kart_use_node || kart_die "没有 Node.js。训练用的模拟引擎是一个 node 进程。"

tmp="$(mktemp)"
trap 'rm -f "$tmp"' EXIT
if ! kart_tool config --root "$KART_ROOT" --config "$CONFIG" --argv-nul > "$tmp"; then
  kart_die "配置 $CONFIG 有错（见上）。"
fi
CFG_ARGS=()
while IFS= read -r -d '' token; do CFG_ARGS+=("$token"); done < "$tmp"

map_id=""
for ((index = 0; index < ${#CFG_ARGS[@]}; index++)); do
  if [ "${CFG_ARGS[$index]}" = "--map" ]; then map_id="${CFG_ARGS[$((index + 1))]}"; fi
done
[ -n "$map_id" ] || map_id="village_R01"

has_name=0
for token in "${CFG_ARGS[@]}"; do [ "$token" = "--name" ] && has_name=1; done
if [ -z "$NAME" ] && [ $has_name -eq 0 ]; then
  NAME="${map_id}-$(date -u +%Y%m%d-%H%M%S)"
fi

NAME_ARGS=()
[ -n "$NAME" ] && NAME_ARGS=(--name "$NAME")
run_name="${NAME:-$map_id}"
run_dir="$KART_ROOT/kart-train/webclone/rl/runs/$run_name"

if [ $DRY -eq 1 ]; then
  kart_head "训练命令行（不会真的开始）"
  printf '  cd %s\n  %s -u train.py' "$KART_ROOT/kart-train/webclone/rl" "$KART_VENV_PY"
  for token in "${CFG_ARGS[@]}" "${NAME_ARGS[@]}" "${PASSTHROUGH[@]}"; do
    case "$token" in
      *[!A-Za-z0-9_./:=+-]*) printf ' %q' "$token" ;;
      *) printf ' %s' "$token" ;;
    esac
  done
  printf '\n\n'
  kart_say "  运行目录：$run_dir"
  exit 0
fi

kart_require_venv
if [ ! -d "$KART_ROOT/assets/p3553" ] || [ -z "$(ls -A "$KART_ROOT/assets/p3553" 2>/dev/null | grep -v IMPORT.md || true)" ]; then
  kart_die "游戏资源还没导入。先运行：
  ./scripts/import-resources.sh --mirror /你的/KartSim/mirror"
fi

mkdir -p "$run_dir"
cp "$CONFIG" "$run_dir/offline-config.yaml"
"$KART_HOST_PYTHON" - "$run_dir/environment.json" "$KART_ROOT" "$CONFIG" "${CFG_ARGS[@]}" "${NAME_ARGS[@]}" "${PASSTHROUGH[@]}" <<'PY'
import json, os, sys, time
sys.path.insert(0, os.path.join(os.environ["KART_ROOT"], "offline"))
from kartsim_offline import util
out, root = sys.argv[1], sys.argv[2]
record = {
    "started": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    "package_version": open(os.path.join(root, "VERSION"), encoding="utf-8").read().strip()
    if os.path.isfile(os.path.join(root, "VERSION")) else "unknown",
    "build": util.read_json(os.path.join(root, "manifests", "build-info.json"), {}),
    "machine": util.machine(),
    "assets": os.path.realpath(os.path.join(root, "assets", "p3553")),
    "argv": sys.argv[3:],
}
with open(out, "w", encoding="utf-8") as handle:
    json.dump(record, handle, indent=1, ensure_ascii=False)
    handle.write("\n")
PY

kart_head "开始训练：$run_name"
kart_note "配置：$CONFIG"
kart_note "日志与模型：$run_dir"
kart_say ""
cd "$KART_ROOT/kart-train/webclone/rl" || kart_die "找不到 rl 目录"
exec "$KART_VENV_PY" -u train.py "${CFG_ARGS[@]}" "${NAME_ARGS[@]}" "${PASSTHROUGH[@]}"
