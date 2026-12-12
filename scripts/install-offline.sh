#!/usr/bin/env bash
# Install the training environment with no network access at all.
#
#   ./scripts/verify-package.sh
#   ./scripts/import-resources.sh --mirror ~/KartSim/mirror
#   ./scripts/install-offline.sh
#
# What it does, in order:
#   1. checks the package digest (unless --skip-verify)
#   2. checks the machine (Fedora, x86_64, glibc, disk) and stops on a blocker
#   3. creates kart-train/.venv from the bundled Python 3.11
#   4. installs numpy + torch from offline/python-wheels (no PyPI, no index)
#   5. installs client/ npm packages from the bundled cache (no registry)
#   6. builds the JS env server with esbuild (no game resources needed)
#   7. writes offline/install-state.json and prints a report
#
# It never touches the system Python, never upgrades the NVIDIA driver and
# never downloads anything. Anything missing stops the install with an
# explanation instead of quietly going online.
set -u
. "$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)/lib.sh"

mode="auto"; python_arg=""; skip_verify=0; skip_npm=0; skip_warm=0
while [ $# -gt 0 ]; do
  case "$1" in
    --cuda) mode="cuda"; shift ;;
    --cpu) mode="cpu"; shift ;;
    --python) python_arg="${2:-}"; [ -n "$python_arg" ] || kart_die "--python 后面要给解释器路径"; shift 2 ;;
    --python=*) python_arg="${1#*=}"; shift ;;
    --skip-verify) skip_verify=1; shift ;;
    --skip-npm) skip_npm=1; shift ;;
    --skip-warm) skip_warm=1; shift ;;
    --force) KART_FORCE_VENV=1; shift ;;
    -h|--help) sed -n '2,20p' "$0"; exit 0 ;;
    *) kart_die "不认识的参数：$1" ;;
  esac
done
export KART_FORCE_VENV="${KART_FORCE_VENV:-0}"

kart_head "安装 KartSim 训练环境 v$(kart_version)（离线）"
kart_require_host_python
kart_note "包目录：$KART_ROOT"
kart_note "安装脚本用的系统 Python：$KART_HOST_PYTHON（不会装任何东西进去）"

if [ ! -f "$KART_ROOT/VERSION" ]; then
  kart_warn "没有 VERSION 文件：这看起来是源码目录而不是发布包，安装会缺少离线依赖。"
fi

if [ $skip_verify -eq 0 ] && [ -f "$KART_MANIFESTS/SHA256SUMS" ]; then
  kart_head "第 1 步：校验包"
  "$KART_SCRIPTS/verify-package.sh" --quiet || kart_die "包不完整，安装中止。"
else
  kart_warn "跳过包校验（--skip-verify 或没有 SHA256SUMS）。"
fi

kart_head "第 2 步：检查这台机器"
kart_tool doctor --root "$KART_ROOT" --gate install || kart_die "这台机器有阻止安装的问题（见上）。"
kart_use_node || kart_die "没有可用的 Node.js 运行时。"
kart_node_ok || kart_die "Node.js 需要 22 以上并且带 npm；离线包里的 offline/node 应该已经满足。"

kart_head "第 3 步：Python 运行环境"
interpreter="$(kart_pick_python "$python_arg")"
kart_note "解释器：$interpreter"
kart_create_venv "$interpreter"

kart_head "第 4 步：离线安装 Python 依赖"
kart_install_wheels "$mode"

torch_cuda="$("$KART_VENV_PY" -c 'import torch;print(torch.version.cuda or "")' 2>/dev/null || true)"
flavor="cpu"; [ -n "$torch_cuda" ] && flavor="cuda"
if [ "$mode" = "cuda" ] && [ "$flavor" = "cpu" ]; then
  kart_die "要求 CUDA 模式（--cuda），但 wheel 装的是 CPU 版 torch。请换带 CUDA wheel 的包。"
fi
if [ "$mode" = "cpu" ] && [ "$flavor" = "cuda" ]; then
  kart_warn "wheel 是 CUDA 版，--cpu 只表示这次不用显卡；torch 仍然可以用 CPU 跑。"
fi

kart_head "第 5 步：离线安装 JS 依赖"
if [ $skip_npm -eq 1 ]; then
  kart_warn "跳过 npm（--skip-npm）；训练会在第一次运行时因为缺少 env-server 而失败。"
else
  kart_install_npm
fi

if [ $skip_warm -eq 0 ] && [ $skip_npm -eq 0 ]; then
  kart_head "第 6 步：构建 JS 模拟服务器"
  kart_warm
fi

kart_head "第 7 步：记录安装结果"
kart_write_state "$flavor" "$interpreter"
kart_ok "安装状态写入 offline/install-state.json"

kart_head "安装报告"
kart_tool doctor --root "$KART_ROOT" || true

kart_say ""
kart_ok "安装完成（模式：$flavor，版本 $(kart_version)）"
kart_say "  下一步："
kart_say "    ./scripts/doctor.sh                      # 再确认一遍"
if [ -d "$KART_ROOT/assets/p3553" ]; then
  kart_say "    ./scripts/train.sh --config configs/ppo.yaml"
else
  kart_warn "游戏资源还没导入：./scripts/import-resources.sh --mirror /你的/KartSim/mirror"
fi
