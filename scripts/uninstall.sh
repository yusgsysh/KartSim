#!/usr/bin/env bash
# Remove what the installer created. Leaves the package, the wheels and the game resources alone.
#
#   ./scripts/uninstall.sh                 # 删掉 .venv、构建副本、node_modules、安装状态
#   ./scripts/uninstall.sh --purge         # 连训练结果（runs/）也删掉
#   ./scripts/uninstall.sh --yes           # 不再问
#
# 不会动 assets/（你的游戏资源）、offline/（离线依赖）和任何包外的文件。
set -u
. "$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)/lib.sh"

purge=0; assume_yes=0
for argument in "$@"; do
  case "$argument" in
    --purge) purge=1 ;;
    --yes|-y) assume_yes=1 ;;
    -h|--help) sed -n '2,12p' "$0"; exit 0 ;;
    *) kart_die "不认识的参数：$argument" ;;
  esac
done

kart_head "卸载 KartSim 训练环境 v$(kart_version)"
targets=(
  "$KART_ROOT/kart-train/.venv"
  "$KART_ROOT/kart-train/webclone/KartSim-src"
  "$KART_ROOT/client/node_modules"
  "$KART_OFFLINE/install-state.json"
  "$KART_OFFLINE/node-packages/cache"
)
if [ $purge -eq 1 ]; then
  targets+=("$KART_ROOT/kart-train/webclone/rl/runs")
fi

kart_say "会删除："
for target in "${targets[@]}"; do
  [ -e "$target" ] && kart_say "  $target"
done
[ $purge -eq 1 ] || kart_say "  （训练结果保留；要一起删加 --purge）"

if [ $assume_yes -eq 0 ]; then
  printf '确认删除这些目录？[y/N] '
  read -r answer
  case "$answer" in
    y|Y|yes|YES) ;;
    *) kart_say "已取消。"; exit 0 ;;
  esac
fi

for target in "${targets[@]}"; do
  if [ -e "$target" ]; then
    rm -rf "$target" && kart_ok "已删除 $target"
  fi
done

kart_say ""
kart_ok "卸载完成。资源（assets/）和离线依赖（offline/）都还在，可以重新安装。"
