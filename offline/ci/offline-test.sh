#!/usr/bin/env bash
# Offline acceptance test, run INSIDE a network-less Fedora container.
#
#   docker run --rm --network none -v "$PWD/pkg:/pkg:ro" -v "$PWD/out:/out" \
#     kartsim-offline-test /pkg/scripts/.. --out /out/offline-test.json
#
# The workflow calls it after `docker build` of a Fedora image with unzip,
# python3 and tar. Nothing here reaches the network: the container has no
# interface at all, which is what makes the result meaningful.
#
#   offline-test.sh --package DIR --out FILE [--resources DIR] [--hours H]
#
# Every step is recorded whether it passes, fails or is skipped; the JSON is what
# docs/OFFLINE-REPORT.md is generated from.
set -u

PACKAGE=""
OUT=""
RESOURCES=""
HOURS="0.03"
while [ $# -gt 0 ]; do
  case "$1" in
    --package) PACKAGE="${2:-}"; shift 2 ;;
    --out) OUT="${2:-}"; shift 2 ;;
    --resources) RESOURCES="${2:-}"; shift 2 ;;
    --hours) HOURS="${2:-}"; shift 2 ;;
    *) echo "unknown argument: $1" >&2; exit 2 ;;
  esac
done
[ -n "$PACKAGE" ] || { echo "--package is required" >&2; exit 2; }
[ -n "$OUT" ] || { echo "--out is required" >&2; exit 2; }
PACKAGE="$(cd "$PACKAGE" && pwd)"
export HOME="${HOME:-/root}"
export PATH="$PACKAGE/offline/node/bin:$PATH"

mkdir -p "$(dirname "$OUT")"
STEPS="$(mktemp)"
# Full logs of every step: the JSON only keeps a summary, and a failing step is
# exactly when the whole output matters.
STEP_LOGS="$(dirname "$OUT")/step-logs"
mkdir -p "$STEP_LOGS"

record() { # name status detail
  printf '%s\t%s\t%s\n' "$1" "$2" "${3:-}" >> "$STEPS"
}
detail_of() { # file [lines]
  [ -f "$1" ] || { printf ''; return; }
  tail -n "${2:-3}" "$1" | tr '\n' ' ' | tr '\t' ' ' | cut -c1-400
}
run_step() { # name command...
  local name="$1"; shift
  local log
  log="$(mktemp)"
  echo "===== $name: $*" >&2
  if "$@" >"$log" 2>&1; then
    cp "$log" "$STEP_LOGS/$name.log" 2>/dev/null || true
    record "$name" pass "$(detail_of "$log")"
    return 0
  fi
  cp "$log" "$STEP_LOGS/$name.log" 2>/dev/null || true
  echo "----- $name 输出（最后 60 行）-----" >&2
  tail -n 60 "$log" >&2
  echo "----- $name 结束 -----" >&2
  record "$name" fail "$(detail_of "$log" 5)"
  return 1
}
skip() { record "$1" skipped "${2:-}"; }

cd "$PACKAGE" || { echo "cannot enter $PACKAGE" >&2; exit 2; }

# 1. the package itself
run_step verify-package ./scripts/verify-package.sh --quiet

# 2. game resources (mounted read-only from the build, never in the ZIP)
if [ -n "$RESOURCES" ] && [ -d "$RESOURCES" ]; then
  if run_step import-resources ./scripts/import-resources.sh --mirror "$RESOURCES"; then
    HAVE_RESOURCES=1
  else
    HAVE_RESOURCES=0
  fi
else
  skip import-resources "构建机没有可用的 p3553 资源（LFS 未拉取）"
  HAVE_RESOURCES=0
fi

# 3. installation, offline
run_step install-offline ./scripts/install-offline.sh

# 4. the runtimes that travelled in the ZIP
if [ -x offline/node/bin/node ]; then
  run_step node-runtime bash -c 'offline/node/bin/node --version && offline/node/bin/npm --version'
else
  record node-runtime fail "offline/node/bin/node 不存在"
fi
if [ -x kart-train/.venv/bin/python ]; then
  run_step python-venv kart-train/.venv/bin/python -c \
    'import numpy, torch, sys; print(sys.version.split()[0], "numpy", numpy.__version__, "torch", torch.__version__)'
  run_step torch-import kart-train/.venv/bin/python -c \
    'import torch; x=torch.ones((64,64)); assert float((x@x).sum())==262144.0; print("cuda", torch.version.cuda, "available", torch.cuda.is_available())'
else
  record python-venv fail "kart-train/.venv 没有建好"
fi

# 5. the C++ engine: the loader proof, then (with resources) the real comparison
if [ -x bin/kart-native-env ]; then
  bash -c 'bin/kart-native-env > /tmp/native.out 2>&1; code=$?; grep -q "usage: kart-native-env" /tmp/native.out || exit 1; [ "$code" -eq 2 ] || exit 1' \
    && record native-binary pass "usage printed, exit 2, loader resolved every library" \
    || record native-binary fail "$(detail_of /tmp/native.out)"
  if ldd bin/kart-native-env 2>&1 | grep -q 'not found'; then
    record native-libraries fail "$(ldd bin/kart-native-env 2>&1 | grep 'not found' | tr '\n' ' ')"
  else
    record native-libraries pass "ldd: no missing library"
  fi
else
  record native-binary fail "bin/kart-native-env 不存在"
fi

if [ -f kart-train/webclone/KartSim-src/client/env-server.mjs ]; then
  record env-server-bundle pass "env-server.mjs built by the installer"
else
  record env-server-bundle fail "安装后没有 env-server.mjs"
fi

./scripts/doctor.sh --json --gate install > /tmp/doctor.json 2>/tmp/doctor.err \
  && record doctor pass "no install blocker" \
  || record doctor fail "$(detail_of /tmp/doctor.err 3)"

if [ "$HAVE_RESOURCES" = "1" ]; then
  # 6. the one thing upstream never ran on x86_64: are the two engines bit-identical?
  parity_log="$(mktemp)"
  kart-train/.venv/bin/python kart-native/tests/run-parity.py \
      --client kart-train/webclone/KartSim-src/client \
      --maps village_R01 \
      --binary "$PACKAGE/bin/kart-native-env" \
      --decisions 1500 --races 6 > "$parity_log" 2>&1
  parity_code=$?
  cp "$parity_log" "$STEP_LOGS/native-parity.log" 2>/dev/null || true
  summary="$(grep -o 'SUMMARY.*' "$parity_log" | tail -n 1)"
  if [ $parity_code -ne 0 ]; then
    record native-parity fail "退出码 $parity_code；${summary:-没有输出}"
    tail -n 40 "$parity_log" >&2
  elif grep -qE 'identical=[1-9]' <<< "$summary" && grep -q 'different=0' <<< "$summary"; then
    record native-parity pass "$summary"
  else
    # Exit code 0 with identical=0 means every map was skipped: nothing was proven.
    record native-parity fail "没有真正比较任何地图：${summary:-没有 SUMMARY 行}"
    tail -n 40 "$parity_log" >&2
  fi

  # 7. a real PPO run, from the package's own scripts
  say_name="ci-smoke"
  if run_step train-smoke ./scripts/train.sh --config configs/ppo.yaml --name "$say_name" --hours "$HOURS"; then
    RUN_DIR="kart-train/webclone/rl/runs/$say_name"
    if [ -f "$RUN_DIR/last.pt" ]; then
      run_step checkpoint-load kart-train/.venv/bin/python -c \
        "import torch; c=torch.load('$RUN_DIR/last.pt', map_location='cpu', weights_only=False); print('keys', sorted(c), 'steps', c['state'].get('steps'))"
    else
      record checkpoint-load fail "训练没有写出 last.pt"
    fi
    if [ -f "$RUN_DIR/last.pt" ]; then
      eval_log="$(mktemp)"
      if ./scripts/evaluate.sh --checkpoint "$RUN_DIR/last.pt" --races 1 > "$eval_log" 2>&1; then
        record evaluate pass "$(grep -m1 'RESULT' "$eval_log" || detail_of "$eval_log" 3)"
      else
        record evaluate fail "$(detail_of "$eval_log" 5)"
      fi
    else
      skip evaluate "没有 checkpoint"
    fi
  else
    record checkpoint-load skipped "训练没有跑起来"
    skip evaluate "训练没有跑起来"
  fi

  bench_log="$(mktemp)"
  if ./scripts/benchmark.sh --hours 0.01 --engine js --out /tmp/bench > "$bench_log" 2>&1; then
    record benchmark pass "$(grep -o '"fps": [0-9.]*' /tmp/bench/*.json 2>/dev/null | head -n 2 | tr '\n' ' ')$(detail_of "$bench_log" 2)"
    cp /tmp/bench/BENCHMARK-REPORT.md "$(dirname "$OUT")/" 2>/dev/null || true
    cp /tmp/bench/benchmark.json "$(dirname "$OUT")/" 2>/dev/null || true
  else
    record benchmark fail "$(detail_of "$bench_log" 4)"
  fi
else
  skip native-parity "需要游戏资源"
  skip train-smoke "需要游戏资源"
  skip checkpoint-load "需要游戏资源"
  skip evaluate "需要游戏资源"
  skip benchmark "需要游戏资源"
fi

python3 - "$STEPS" "$OUT" "$HAVE_RESOURCES" <<'PY'
import json, os, sys, time
steps_path, out, have_resources = sys.argv[1], sys.argv[2], sys.argv[3]
steps = []
with open(steps_path, encoding="utf-8") as handle:
    for line in handle:
        parts = line.rstrip("\n").split("\t")
        if len(parts) >= 2:
            steps.append({"name": parts[0], "status": parts[1], "detail": parts[2] if len(parts) > 2 else ""})
failed = [step for step in steps if step["status"] == "fail"]
payload = {
    "status": "failed" if failed else "ok",
    "network": "docker --network none (no interface in the container)",
    "created": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    "steps": steps,
    "failed": len(failed),
    "skipped_reason": "" if have_resources == "1"
        else "构建机没有拉到 p3553 游戏资源（版权，不进包），所以训练/评测/parity 没有执行",
}
with open(out, "w", encoding="utf-8") as handle:
    json.dump(payload, handle, indent=1, ensure_ascii=False)
    handle.write("\n")
print(json.dumps(payload, indent=1, ensure_ascii=False))
sys.exit(1 if failed else 0)
PY
