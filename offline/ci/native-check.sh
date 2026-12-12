#!/usr/bin/env bash
# Build and check the C++ engine inside the Fedora image the package targets.
# Run by .github/workflows/release-offline.yml; also usable by hand:
#
#   docker run --rm -v "$PWD:/w" -w /w fedora:42 bash /w/offline/ci/native-check.sh --out /w/native.json
#
# Writes one JSON file: compiler, ELF facts, required libraries, the mathcheck
# comparison against Node, and which Fedora packages provide the libraries.
set -euo pipefail

OUT=""
FLAVOR="$(sed -n 's/^VERSION_ID=//p' /etc/os-release | tr -d '"')"
while [ $# -gt 0 ]; do
  case "$1" in
    --out) OUT="${2:-}"; shift 2 ;;
    *) echo "unknown argument: $1" >&2; exit 2 ;;
  esac
done
[ -n "$OUT" ] || { echo "--out is required" >&2; exit 2; }

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT"

echo "== 安装编译工具（容器内，仅构建期）" >&2
dnf install -y --setopt=install_weak_deps=False --setopt=tsflags=nodocs \
  gcc-c++ binutils nodejs python3 tar unzip findutils >/dev/null

echo "== 编译 kart-native（使用项目自带的 build.sh，未改动）" >&2
cd kart-native
CXX=g++ sh build.sh
g++ -std=c++17 -O2 -flto -ffp-contract=off -fno-fast-math -Wall -Wextra \
  -Wno-unused-parameter -o build/mathcheck tests/mathcheck.cpp
echo "== mathcheck：C++ 与 Node 的 13 个数学函数逐个对比" >&2
MATH="$(node tests/mathcheck.mjs 400000 | ./build/mathcheck | tail -n 20)"
echo "$MATH" >&2
cd "$ROOT"

python3 - "$OUT" "$MATH" "$FLAVOR" <<'PY'
import json, os, re, subprocess, sys
out, math, fedora = sys.argv[1], sys.argv[2], sys.argv[3]
sys.path.insert(0, os.path.join(os.getcwd(), "offline"))
from kartsim_offline import util

binary = os.path.join("kart-native", "build", "kart-native-env")
info = util.elf_report(binary)
libraries = util.ldd(binary)

# Which Fedora package provides each needed library, from the package database.
providers = {}
for library in libraries.get("libraries", []):
    path = library.get("path") or ""
    if not path:
        continue
    result = subprocess.run(["rpm", "-qf", path], capture_output=True, text=True)
    providers[library["name"]] = result.stdout.strip() or "未登记"

differences = re.findall(r"(\d+)\s+different", math)
identical = bool(differences) and all(value == "0" for value in differences)
compiler = subprocess.run(["g++", "--version"], capture_output=True, text=True).stdout.splitlines()[0]
payload = {
    "status": "ok" if info.get("elf") and identical else "failed",
    "fedora": fedora,
    "compiler": compiler,
    "elf": info.get("elf", False),
    "bits": info.get("bits"),
    "machine": info.get("machine"),
    "size": info.get("size"),
    "needed": info.get("needed", []),
    "symbol_versions": info.get("symbol_versions", []),
    "glibc_required": max((name[6:] for name in info.get("symbol_versions", []) if name.startswith("GLIBC_")),
                          key=lambda text: tuple(int(part) for part in text.split(".")), default=""),
    "ldd_ok": libraries.get("ok", False),
    "ldd_missing": libraries.get("missing", []),
    "library_providers": providers,
    "mathcheck": {"raw": math, "different": differences},
}
with open(out, "w", encoding="utf-8") as handle:
    json.dump(payload, handle, indent=1, ensure_ascii=False)
    handle.write("\n")
print(json.dumps(payload, indent=1, ensure_ascii=False))
PY
