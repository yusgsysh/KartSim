#!/usr/bin/env bash
# Measure this machine's training throughput with the real trainer.
#
#   ./scripts/benchmark.sh                          # JS 引擎 + C++ 引擎各跑 3 分钟
#   ./scripts/benchmark.sh --hours 0.02 --engine js # 只测 JS 引擎，约 1 分钟
#   ./scripts/benchmark.sh --out ./benchmark        # 报告写到指定目录
#
# 报告里只有实测数字：决策/秒取自训练自己写的 progress.csv，显卡取自 nvidia-smi。
# 测不到就写「未测到」，不填估算值。
set -u
. "$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)/lib.sh"

CONFIG="$KART_ROOT/configs/ppo.yaml"
HOURS="0.05"
ENGINE="auto"
OUT="$KART_ROOT/benchmark-$(date -u +%Y%m%d-%H%M%S)"
MAP=""
MAP_SET=0

while [ $# -gt 0 ]; do
  case "$1" in
    --config) CONFIG="${2:-}"; shift 2 ;;
    --hours) HOURS="${2:-}"; shift 2 ;;
    --hours=*) HOURS="${1#*=}"; shift ;;
    --engine) ENGINE="${2:-}"; shift 2 ;;
    --engine=*) ENGINE="${1#*=}"; shift ;;
    --map) MAP="${2:-}"; MAP_SET=1; shift 2 ;;
    --map=*) MAP="${1#*=}"; MAP_SET=1; shift ;;
    --out) OUT="${2:-}"; shift 2 ;;
    --out=*) OUT="${1#*=}"; shift ;;
    -h|--help) sed -n '2,11p' "$0"; exit 0 ;;
    *) kart_die "不认识的参数：$1" ;;
  esac
done

kart_require_host_python
kart_require_venv
kart_use_node || kart_die "没有 Node.js 运行时。"

case "$ENGINE" in
  auto|both) engines=("js"); [ -x "$KART_NATIVE" ] && engines+=("native") ;;
  js|native) engines=("$ENGINE") ;;
  *) kart_die "--engine 只能是 auto、js、native 或 both。" ;;
esac
if [ "$ENGINE" = "native" ] && [ ! -x "$KART_NATIVE" ]; then
  kart_die "没有 bin/kart-native-env，不能测 C++ 引擎。"
fi
if [ ! -d "$KART_ROOT/assets/p3553" ]; then
  kart_die "游戏资源还没导入：./scripts/import-resources.sh --mirror /你的/KartSim/mirror"
fi

tmp="$(mktemp)"
trap 'rm -f "$tmp"' EXIT
if ! kart_tool config --root "$KART_ROOT" --config "$CONFIG" --argv-nul > "$tmp"; then
  kart_die "配置 $CONFIG 有错。"
fi
CFG_ARGS=()
while IFS= read -r -d '' token; do CFG_ARGS+=("$token"); done < "$tmp"
if [ $MAP_SET -eq 0 ]; then
  MAP="village_R01"
  for ((index = 0; index < ${#CFG_ARGS[@]}; index++)); do
    if [ "${CFG_ARGS[$index]}" = "--map" ]; then MAP="${CFG_ARGS[$((index + 1))]}"; fi
  done
fi

mkdir -p "$OUT"
kart_head "Benchmark（每个引擎 $HOURS 小时，地图 $MAP）"
kart_note "输出：$OUT"
stamp="$(date -u +%Y%m%d-%H%M%S)"
logs=()

for engine in "${engines[@]}"; do
  name="bench-${engine}-${stamp}"
  kart_say ""
  kart_note "开始测 $engine 引擎（任务名 $name）"
  (
    cd "$KART_ROOT/kart-train/webclone/rl" || exit 1
    "$KART_VENV_PY" -u train.py "${CFG_ARGS[@]}" --map "$MAP" --name "$name" \
      --hours "$HOURS" --engine "$engine" > "$OUT/$engine.log" 2>&1
  )
  code=$?
  if [ $code -ne 0 ]; then
    kart_warn "$engine 引擎的测量失败（退出码 $code），日志：$OUT/$engine.log"
  fi
  logs+=("$engine")
done

"$KART_HOST_PYTHON" - "$OUT" "$MAP" "$HOURS" "$KART_ROOT" "${logs[@]}" <<'PY'
import csv, glob, json, os, statistics, subprocess, sys, time

out, map_id, hours, root = sys.argv[1:5]
engines = sys.argv[5:]
runs = []
for engine in engines:
    log_path = os.path.join(out, f"{engine}.log")
    log = ""
    if os.path.isfile(log_path):
        log = open(log_path, encoding="utf-8", errors="replace").read()
    run_dir = os.path.join(root, "kart-train", "webclone", "rl", "runs")
    # progress.csv lives in runs/<name>; take the newest directory this run wrote.
    candidates = sorted(glob.glob(os.path.join(run_dir, f"bench-{engine}-*")), key=os.path.getmtime)
    rows, device, decision_ms = [], "未记录", ""
    if candidates:
        folder = candidates[-1]
        csv_path = os.path.join(folder, "progress.csv")
        if os.path.isfile(csv_path):
            with open(csv_path, encoding="utf-8") as handle:
                rows = [row for row in csv.DictReader(handle) if row.get("fps")]
        config_path = os.path.join(folder, "config.json")
        if os.path.isfile(config_path):
            try:
                config = json.load(open(config_path, encoding="utf-8"))
                decision_ms = round(float(config.get("repeat", 2)) * 16, 1)
            except (OSError, ValueError, TypeError):
                pass
    for line in log.splitlines():
        if "device=" in line and "engine=" in line:
            for part in line.split():
                if part.startswith("device="):
                    device = part.split("=", 1)[1]
    fps = [float(row["fps"]) for row in rows if row.get("fps")]
    value = round(statistics.median(fps[-5:]), 1) if fps else None
    status = "ok" if value else "failed"
    note = f"{len(rows)} 轮" if rows else "没有 progress.csv（训练没起来）"
    if log and "Traceback" in log:
        note += "；日志里有异常"
    runs.append({"engine": engine, "device": device, "fps": value, "decision_ms": decision_ms,
                 "note": note, "status": status})

gpu = []
if subprocess.run(["sh", "-c", "command -v nvidia-smi"], capture_output=True).returncode == 0:
    result = subprocess.run(["nvidia-smi", "--query-gpu=name,driver_version,memory.total",
                             "--format=csv,noheader"], capture_output=True, text=True)
    gpu = [line.strip() for line in result.stdout.splitlines() if line.strip()]

lines = [f"# Benchmark 报告（{time.strftime('%Y-%m-%d %H:%M:%S')}）", "",
         f"- 地图：`{map_id}`", f"- 每个引擎时长：{hours} 小时",
         f"- 显卡：{'; '.join(gpu) if gpu else '没有 nvidia-smi'}",
         f"- 主机：{os.uname().nodename} · {os.cpu_count()} 核 · "
         f"{round(int(open('/proc/meminfo').readline().split()[1]) / 1048576, 1)} GiB 内存", "",
         "| 引擎 | 设备 | 决策/秒 | 决策间隔 | 状态 | 备注 |", "|---|---|---|---|---|---|"]
for run in runs:
    lines.append(f"| {run['engine']} | {run['device']} | {run['fps'] if run['fps'] is not None else '未测到'} | "
                 f"{run['decision_ms'] or ''} ms | {run['status']} | {run['note']} |")
lines += ["", "决策/秒取 `progress.csv` 最后五轮的中位数（训练自己记录的 fps）。",
          "运行目录：`kart-train/webclone/rl/runs/bench-*`，日志在本报告同级目录。", ""]
report = os.path.join(out, "BENCHMARK-REPORT.md")
open(report, "w", encoding="utf-8").write("\n".join(lines))
payload = {"runs": runs, "gpu": ", ".join(gpu), "map": map_id, "hours": hours,
           "status": "ok" if all(run["fps"] for run in runs) else "failed",
           "host": os.uname().nodename, "cpus": os.cpu_count()}
open(os.path.join(out, "benchmark.json"), "w", encoding="utf-8").write(
    json.dumps(payload, ensure_ascii=False, indent=1) + "\n")
print(json.dumps(payload, ensure_ascii=False, indent=1))
PY

kart_say ""
kart_ok "报告：$OUT/BENCHMARK-REPORT.md"
