#!/usr/bin/env bash
# Shared helpers for the scripts in this folder. Sourced, never run.
#
# Everything is derived from this file's location, so the package works from
# any directory and can be moved after installation.

set -o pipefail

KART_SCRIPTS="$(CDPATH= cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
KART_ROOT="${KARTSIM_PKG_ROOT:-$(CDPATH= cd -- "$KART_SCRIPTS/.." && pwd)}"
export KART_ROOT

KART_VENV="$KART_ROOT/kart-train/.venv"
KART_VENV_PY="$KART_VENV/bin/python"
KART_NODE_DIR="$KART_ROOT/offline/node/bin"
KART_NATIVE="$KART_ROOT/bin/kart-native-env"
KART_UV="$KART_ROOT/bin/uv"
KART_MANIFESTS="$KART_ROOT/manifests"
KART_OFFLINE="$KART_ROOT/offline"
export KART_OFFLINE KART_VENV KART_VENV_PY KART_NODE_DIR KART_MANIFESTS

if [ -t 1 ]; then
  KART_C_RESET=$'\033[0m'; KART_C_RED=$'\033[31m'; KART_C_GREEN=$'\033[32m'
  KART_C_YELLOW=$'\033[33m'; KART_C_BOLD=$'\033[1m'
else
  KART_C_RESET=""; KART_C_RED=""; KART_C_GREEN=""; KART_C_YELLOW=""; KART_C_BOLD=""
fi

kart_head() { printf '\n%s== %s%s\n' "$KART_C_BOLD" "$*" "$KART_C_RESET"; }
kart_say()  { printf '%s\n' "$*"; }
kart_ok()   { printf '  %s[好]%s %s\n' "$KART_C_GREEN" "$KART_C_RESET" "$*"; }
kart_note() { printf '  %s[做]%s %s\n' "$KART_C_BOLD" "$KART_C_RESET" "$*"; }
kart_warn() { printf '  %s[警告]%s %s\n' "$KART_C_YELLOW" "$KART_C_RESET" "$*" >&2; }
kart_err()  { printf '  %s[错误]%s %s\n' "$KART_C_RED" "$KART_C_RESET" "$*" >&2; }
kart_die()  { kart_err "$*"; exit 1; }

# The interpreter that runs this package's own tooling. It must be a system
# Python (>= 3.10) and must never be the training environment.
kart_host_python() {
  if [ -n "${KART_HOST_PYTHON:-}" ] && [ -x "$KART_HOST_PYTHON" ]; then
    printf '%s' "$KART_HOST_PYTHON"; return 0
  fi
  local candidate
  for candidate in python3.13 python3.12 python3.11 python3.10 python3; do
    command -v "$candidate" >/dev/null 2>&1 || continue
    if "$candidate" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' 2>/dev/null; then
      command -v "$candidate"; return 0
    fi
  done
  return 1
}

kart_require_host_python() {
  KART_HOST_PYTHON="$(kart_host_python)" || kart_die "找不到 Python 3.10 以上。Fedora 自带 python3；这个包用的是系统 Python 跑安装脚本，训练环境另建在 kart-train/.venv。"
  export KART_HOST_PYTHON
}

# The offline tooling itself.
kart_tool() {
  # Every script that reaches this needs the host interpreter; asking for it here
  # means a missing call cannot turn into "unbound variable" halfway through.
  [ -n "${KART_HOST_PYTHON:-}" ] || kart_require_host_python
  PYTHONPATH="$KART_OFFLINE${PYTHONPATH:+:$PYTHONPATH}" "$KART_HOST_PYTHON" -m kartsim_offline "$@"
}

# Put the bundled Node first on PATH (the trainer runs `node env-server.mjs`).
kart_use_node() {
  if [ -x "$KART_NODE_DIR/node" ]; then
    case ":$PATH:" in
      *":$KART_NODE_DIR:"*) ;;
      *) PATH="$KART_NODE_DIR:$PATH" ;;
    esac
    export PATH
    return 0
  fi
  if command -v node >/dev/null 2>&1; then
    kart_warn "没有用包里的 Node，改用系统的 $(node --version)"
    return 0
  fi
  return 1
}

kart_node_ok() {
  local major
  command -v node >/dev/null 2>&1 || return 1
  command -v npm >/dev/null 2>&1 || return 1
  major="$(node --version 2>/dev/null | sed 's/^v//; s/\..*//')"
  [ -n "$major" ] && [ "$major" -ge 22 ] 2>/dev/null
}

kart_venv_ok() {
  [ -x "$KART_VENV_PY" ] && "$KART_VENV_PY" -c 'import sys' >/dev/null 2>&1
}

kart_require_venv() {
  kart_venv_ok || kart_die "训练环境还没装好（$KART_VENV）。先运行 ./scripts/install-offline.sh。"
}

# Runs the doctor and returns its exit code; --install-only ignores the checks
# that only matter once game resources are imported.
kart_doctor() {
  kart_tool doctor --root "$KART_ROOT" "$@"
}

kart_version() {
  if [ -f "$KART_ROOT/VERSION" ]; then cat "$KART_ROOT/VERSION"; else printf 'unknown'; fi
}

kart_join() {
  local separator="$1"; shift
  local first=1 part
  for part in "$@"; do
    if [ $first -eq 1 ]; then first=0; else printf '%s' "$separator"; fi
    printf '%s' "$part"
  done
}

# --- installation steps shared by install-offline.sh and install-online.sh ---

# The package's own tooling, run by the training environment's interpreter
# (it needs numpy/torch for the source sync and the bundling).
kart_tool_venv() {
  PYTHONPATH="$KART_OFFLINE${PYTHONPATH:+:$PYTHONPATH}" "$KART_VENV_PY" -m kartsim_offline "$@"
}

kart_python_runs() {
  [ -x "$1" ] || return 1
  "$1" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' >/dev/null 2>&1
}

kart_pick_python() {
  # $1: explicit --python, may be empty. Prints the interpreter to build the venv from.
  if [ -n "${1:-}" ]; then
    kart_python_runs "$1" || kart_die "--python 指向的 $1 不存在、不可执行，或者不是 Python 3.10 以上。"
    printf '%s' "$1"; return 0
  fi
  # python-build-standalone's bin/python3 is a symlink to bin/python3.11; a
  # tool that does not restore symlinks would leave a short text file there, so
  # every candidate is actually executed before it is chosen.
  local candidate
  for candidate in "$KART_OFFLINE/python/bin/python3" "$KART_OFFLINE/python/bin/python3.11" \
                   "$KART_OFFLINE"/python/*/bin/python3; do
    [ -e "$candidate" ] || continue
    if kart_python_runs "$candidate"; then printf '%s' "$candidate"; return 0; fi
  done
  kart_warn "包里没有可用的独立 Python 运行时，改用系统的 $(kart_host_python)。"
  kart_host_python
}

kart_create_venv() {
  # $1: interpreter to use
  local python="$1"
  if [ -d "$KART_VENV" ] && [ "${KART_FORCE_VENV:-0}" != "1" ]; then
    if kart_venv_ok; then
      kart_ok "训练环境已存在：$KART_VENV"
      return 0
    fi
    kart_warn "现有的 .venv 有问题，重建。"
    rm -rf "$KART_VENV"
  fi
  rm -rf "$KART_VENV"
  kart_note "用 $python 创建 $KART_VENV"
  if [ -x "$KART_UV" ]; then
    "$KART_UV" venv --python "$python" "$KART_VENV" || kart_die "uv 创建虚拟环境失败。"
  else
    "$python" -m venv "$KART_VENV" || kart_die "python -m venv 失败（Fedora 可能需要装 python3-venv）。"
  fi
  kart_venv_ok || kart_die "虚拟环境创建后不能运行：$KART_VENV_PY"
  kart_ok "训练环境已创建：$("$KART_VENV_PY" -c 'import sys;print(sys.version.split()[0])')"
}

kart_check_abi() {
  local abi count tags
  abi="$("$KART_VENV_PY" -c 'import sys;print("cp%d%d" % sys.version_info[:2])')"
  count="$(ls "${KART_WHEELS:-$KART_OFFLINE/python-wheels}" 2>/dev/null | grep -c -- "$abi" || true)"
  if [ "${count:-0}" -eq 0 ]; then
    tags="$(ls "${KART_WHEELS:-$KART_OFFLINE/python-wheels}" 2>/dev/null | grep -o 'cp3[0-9]*' | sort -u | tr '\n' ' ')"
    kart_die "这个包里的 wheel 是给 ${tags:-未知 ABI} 的，而当前解释器是 $("$KART_VENV_PY" -c 'import sys;print(sys.version.split()[0])')（$abi）。
wheel 和解释器必须同一个 ABI：请确认 offline/python 是包内自带的 Python 3.11 没有被替换过，
或者换一个与你的 Python 版本匹配的包。"
  fi
  kart_ok "$count 个 wheel 适用于 $abi"
}

kart_install_wheels() {
  # $1: auto | cuda | cpu
  local requested="${1:-auto}" mode dir lock
  local cpu_dir="$KART_OFFLINE/python-wheels"
  local cuda_dir="$KART_OFFLINE/python-wheels-cuda"
  local have_cpu=0 have_cuda=0
  [ -d "$cpu_dir" ] && [ -n "$(ls -A "$cpu_dir" 2>/dev/null)" ] && have_cpu=1
  [ -d "$cuda_dir" ] && [ -n "$(ls -A "$cuda_dir" 2>/dev/null)" ] && have_cuda=1
  case "$requested" in
    cuda)
      [ $have_cuda -eq 1 ] || kart_die "要求 CUDA 模式，但没有 offline/python-wheels-cuda。CUDA 依赖是单独的分卷，见 docs/INSTALL.md。"
      mode="cuda" ;;
    cpu) mode="cpu" ;;
    *)
      if [ $have_cuda -eq 1 ] && command -v nvidia-smi >/dev/null 2>&1; then mode="cuda"; else mode="cpu"; fi ;;
  esac
  if [ "$mode" = "cuda" ]; then
    dir="$cuda_dir"; lock="$KART_MANIFESTS/requirements-cuda.lock"
  else
    dir="$cpu_dir"; lock="$KART_MANIFESTS/requirements.lock"
    [ $have_cpu -eq 1 ] || kart_die "缺少 $cpu_dir：这个包没有带 Python 依赖。用 ./scripts/install-online.sh（需要联网），或者换一个带 wheel 的包。"
  fi
  [ -x "$KART_UV" ] || kart_die "缺少 bin/uv。"
  KART_WHEELS="$dir"
  kart_check_abi
  if [ -f "$lock" ]; then
    kart_note "从本地 wheel 安装 $mode 依赖（版本锁定在 manifests/$(basename "$lock")）"
    "$KART_UV" pip install --python "$KART_VENV_PY" --no-index --find-links "$dir" \
      --no-progress -r "$lock" || kart_die "离线安装 Python 依赖失败（见上面的 uv 报错）。"
  else
    kart_warn "没有 $(basename "$lock")，按 numpy/torch 的依赖关系从本地 wheel 解析。"
    "$KART_UV" pip install --python "$KART_VENV_PY" --no-index --find-links "$dir" \
      --no-progress numpy torch || kart_die "离线安装 Python 依赖失败。"
  fi
  kart_ok "Python 依赖已安装（$mode）"
}

kart_install_npm() {
  local cache="$KART_OFFLINE/node-packages/cache"
  local archive="$KART_OFFLINE/node-packages/npm-cache.tar"
  [ -d "$KART_ROOT/client" ] || kart_die "缺少 client/：无法构建 JS 模拟服务器。"
  if [ -f "$archive" ] && [ ! -d "$cache" ]; then
    kart_note "展开 npm 离线缓存"
    mkdir -p "$cache"
    tar -xf "$archive" -C "$cache" || kart_die "npm 缓存展开失败：$archive"
  fi
  if [ ! -d "$cache" ]; then
    kart_die "没有 npm 离线缓存（$cache）。构建 JS 模拟服务器需要 client/ 的依赖。"
  fi
  kart_note "离线安装 client/ 的 npm 依赖（不访问 npm registry）"
  if ! ( cd "$KART_ROOT/client" && npm ci --offline --cache "$cache" --no-audit --no-fund ); then
    kart_die "npm ci --offline 失败。缓存可能不完整；请重新下载这个包，或用 ./scripts/install-online.sh。"
  fi
  kart_ok "npm 依赖已离线安装"
}

kart_warm() {
  kart_note "构建 JS 模拟服务器（esbuild 打包，不需要游戏资源）"
  # --skip-profiles would leave kart-profiles.json for the first training to
  # build; generating it now (when the game containers are already imported)
  # means the first run and the parity check have it from the start. Without
  # resources warm only warns and carries on.
  kart_tool_venv warm --root "$KART_ROOT" || kart_die "构建 JS 模拟服务器失败。"
}

kart_write_state() {
  # $1: install mode (cuda/cpu), $2: interpreter used
  local mode="$1" python="$2" node_version wheels resources
  node_version="$(node --version 2>/dev/null || echo '')"
  wheels="$({ ls "$KART_OFFLINE/python-wheels"/*.whl 2>/dev/null; ls "$KART_OFFLINE/python-wheels-cuda"/*.whl 2>/dev/null; } | wc -l)"
  resources="$("$KART_HOST_PYTHON" - <<'PY' 2>/dev/null || echo '{}'
import json, os, sys
sys.path.insert(0, os.environ["KART_OFFLINE"])
from kartsim_offline import resources
from kartsim_offline.paths import layout
print(json.dumps(resources.summary(layout())))
PY
)"
  "$KART_HOST_PYTHON" - "$mode" "$python" "$node_version" "$wheels" "$resources" <<'PY'
import json, os, sys, time
sys.path.insert(0, os.environ["KART_OFFLINE"])
from kartsim_offline.paths import layout
from kartsim_offline import util
mode, python, node_version, wheels, resources = sys.argv[1:6]
state = layout().state()
state["install"] = {
    "mode": mode,
    "installed_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    "python": python,
    "venv": str(layout().venv_python),
    "node": node_version,
    "wheels": int(wheels or 0),
    "resources": json.loads(resources or "{}"),
    "package_version": layout().version(),
    "machine": util.machine(),
}
layout().save_state(state)
PY
}

