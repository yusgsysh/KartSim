#!/usr/bin/env bash
# Install with network access (for a machine that has it), then run offline afterwards.
#
# Use this when you have a git checkout rather than the release ZIP, or when the
# release ZIP's wheel directory was not downloaded. The result is the same
# kart-train/.venv; after this script nothing needs the network again.
#
#   ./scripts/install-online.sh              # CUDA 版 torch（有 NVIDIA 显卡时）
#   ./scripts/install-online.sh --cpu        # 强制 CPU 版
#   ./scripts/install-online.sh --cuda       # 强制 CUDA 版（cu128）
set -u
. "$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)/lib.sh"

mode="auto"; python_arg=""; skip_verify=0; skip_warm=0
while [ $# -gt 0 ]; do
  case "$1" in
    --cuda) mode="cuda"; shift ;;
    --cpu) mode="cpu"; shift ;;
    --python) python_arg="${2:-}"; shift 2 ;;
    --python=*) python_arg="${1#*=}"; shift ;;
    --skip-verify) skip_verify=1; shift ;;
    --skip-warm) skip_warm=1; shift ;;
    --force) KART_FORCE_VENV=1; shift ;;
    -h|--help) sed -n '2,12p' "$0"; exit 0 ;;
    *) kart_die "不认识的参数：$1" ;;
  esac
done
export KART_FORCE_VENV="${KART_FORCE_VENV:-0}"

kart_head "安装 KartSim 训练环境 v$(kart_version)（联网）"
kart_require_host_python

if [ $skip_verify -eq 0 ] && [ -f "$KART_MANIFESTS/SHA256SUMS" ]; then
  "$KART_SCRIPTS/verify-package.sh" --quiet || kart_die "包不完整，安装中止。"
fi

if [ "$mode" = "auto" ]; then
  if command -v nvidia-smi >/dev/null 2>&1; then mode="cuda"; else mode="cpu"; fi
  kart_note "自动选择：$mode"
fi

kart_head "Python 运行环境"
interpreter="$(kart_pick_python "$python_arg")"
kart_create_venv "$interpreter"

if [ ! -x "$KART_UV" ]; then
  kart_die "缺少 bin/uv：联网安装也要用它。从 https://github.com/astral-sh/uv/releases 取一个放到 bin/uv。"
fi

kart_head "安装 Python 依赖（联网）"
case "$mode" in
  cuda)
    kart_note "torch：CUDA 12.8 wheel（需要 NVIDIA 驱动 570.26 以上）"
    "$KART_UV" pip install --python "$KART_VENV_PY" --no-progress numpy \
      || kart_die "numpy 安装失败。"
    "$KART_UV" pip install --python "$KART_VENV_PY" --no-progress \
      --index-url https://download.pytorch.org/whl/cu128 torch \
      || kart_die "CUDA 版 torch 安装失败。"
    ;;
  cpu)
    kart_note "torch：CPU wheel"
    "$KART_UV" pip install --python "$KART_VENV_PY" --no-progress \
      --index-url https://download.pytorch.org/whl/cpu numpy torch \
      || kart_die "CPU 版 torch 安装失败。"
    ;;
  *) kart_die "内部错误：未知模式 $mode" ;;
esac

kart_head "JS 依赖（联网）"
node_dir="$KART_ROOT/offline/node/bin"
if [ -x "$node_dir/node" ]; then
  kart_use_node
elif kart_node_ok; then
  kart_warn "用系统的 node $(node --version)"
else
  kart_die "没有 Node.js 22 以上。发行版：sudo dnf install nodejs（Fedora 42 是 22）；或者用带 offline/node 的发布包。"
fi
kart_note "npm install（用 client/package-lock.json）"
if ! ( cd "$KART_ROOT/client" && npm ci --no-audit --no-fund ); then
  kart_die "npm ci 失败（多半是网络）。"
fi
kart_ok "npm 依赖已安装"

if [ $skip_warm -eq 0 ]; then
  kart_head "构建 JS 模拟服务器"
  kart_warm
fi

kart_head "记录安装结果"
kart_write_state "$mode" "$interpreter"
kart_head "安装报告"
kart_tool doctor --root "$KART_ROOT" || true

kart_say ""
kart_ok "安装完成（$mode）。以后运行不再需要网络。"
kart_say "  ./scripts/train.sh --config configs/ppo.yaml"
