"""Environment diagnosis: what this machine and this package can actually do.

`scripts/doctor.sh` runs this before and after installation. Every check says
whether it blocks installation, blocks training on the GPU, or is only worth
knowing. Nothing here downloads or installs anything.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path

from . import util
from .paths import Layout

OK, WARN, BLOCK = "ok", "warn", "block"

# The CUDA wheels in offline/python-wheels are cu128: they need a driver from
# the 570.26 family and a GPU of compute capability 7.5 or newer (Turing).
MIN_DRIVER = (570, 26)
MIN_COMPUTE = 75
TARGET_FEDORA = (42, 45)
MIN_GLIBC = "2.28"


@dataclass
class Check:
    name: str
    status: str
    detail: str
    blocks: str = ""            # "" | "install" | "cuda" | "train"


@dataclass
class Report:
    checks: list = field(default_factory=list)
    facts: dict = field(default_factory=dict)

    def add(self, name, status, detail, blocks=""):
        self.checks.append(Check(name, status, detail, blocks))
        return self.checks[-1]

    def ok(self, name, detail, blocks=""):
        return self.add(name, OK, detail, blocks)

    def warn(self, name, detail, blocks=""):
        return self.add(name, WARN, detail, blocks)

    def block(self, name, detail, blocks="install"):
        return self.add(name, BLOCK, detail, blocks)

    @property
    def failures(self):
        return [check for check in self.checks if check.status == BLOCK]

    def exit_code(self) -> int:
        return 1 if self.failures else 0

    def as_json(self) -> dict:
        return {"checks": [check.__dict__ for check in self.checks], "facts": self.facts,
                "failures": len(self.failures), "problems": [c.detail for c in self.failures]}


def _mask(text: str, limit: int = 120) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def check_os(report: Report) -> None:
    machine = util.machine()
    report.facts["machine"] = machine
    release = machine["release"]
    fedora = util.fedora_version(release)
    if machine["arch"] != "x86_64":
        report.block("系统架构", f"这个包只有 x86_64 版本，本机是 {machine['arch']}。")
    else:
        report.ok("系统架构", "x86_64")
    glibc = machine["glibc"]
    report.facts["glibc"] = glibc
    if glibc and _version_tuple(glibc) < _version_tuple(MIN_GLIBC):
        report.block("glibc", f"本机 glibc {glibc} 太旧（至少要 {MIN_GLIBC}）。")
    elif glibc:
        report.ok("glibc", f"{glibc}（包里的程序要求 ≥ {MIN_GLIBC}）")
    if fedora is None:
        report.warn("系统发行版",
                    f"{release.get('PRETTY_NAME', '未知系统')}：这个包按 Fedora {TARGET_FEDORA[0]}–{TARGET_FEDORA[1]} "
                    f"验证，其它发行版能跑但不保证。")
    elif TARGET_FEDORA[0] <= fedora <= TARGET_FEDORA[1]:
        report.ok("系统发行版", f"Fedora {fedora}")
    else:
        report.warn("系统发行版",
                    f"Fedora {fedora} 不在打包验证范围（Fedora {TARGET_FEDORA[0]}–{TARGET_FEDORA[1]}）内。")
    free = util.disk_free_gb(Path("/"))
    report.facts["disk_free_gb"] = round(free, 1)
    if free < 8:
        report.block("磁盘空间", f"根分区只剩 {free:.1f} GiB，训练环境加模型至少要 8 GiB。")
    else:
        report.ok("磁盘空间", f"{free:.1f} GiB 可用")
    memory = machine["memory_mb"]
    if memory and memory < 8 * 1024:
        report.warn("内存", f"{memory} MiB：够跑，但这个包的默认配置按 16 GiB 定。")
    else:
        report.ok("内存", f"{memory // 1024} GiB")


def _version_tuple(text: str) -> tuple:
    parts = re.findall(r"\d+", text or "")
    return tuple(int(part) for part in parts[:3]) or (0,)


def check_package_files(report: Report, layout: Layout) -> None:
    version = layout.version()
    if version == "unknown":
        report.warn("VERSION", "没有 VERSION 文件（从源码目录运行时正常）。")
    else:
        report.ok("VERSION", version)
    build = layout.build_info()
    report.facts["build"] = {key: build.get(key) for key in
                             ("version", "commit", "created", "target", "torch", "python", "node")}
    missing = [str(path.relative_to(layout.root)) for path in
               (layout.trainer, layout.configs / "ppo.yaml", layout.root / "scripts" / "install-offline.sh")
               if not path.exists()]
    if missing:
        report.block("包内容", "缺少：" + "、".join(missing))
    else:
        report.ok("包内容", "训练程序、配置和脚本齐全")


def check_python_runtime(report: Report, layout: Layout) -> None:
    runtime = layout.python_runtime
    candidates = []
    if runtime.is_dir():
        # Either a python-build-standalone install_only tree unpacked directly
        # into offline/python (bin/python3), or a versioned folder inside it.
        candidates = [path for path in [runtime / "bin" / "python3", *sorted(runtime.glob("*/bin/python3"))]
                      if path.is_file()]
    if not candidates:
        report.warn("独立 Python", f"没有离线 Python 运行时（{runtime}/）；安装会用系统 python3。", blocks="install")
        report.facts["python_runtime"] = None
        return
    python = candidates[0]
    result = util.run([str(python), "-c", "import sys; print(sys.version.split()[0])"], timeout=60)
    if result.returncode != 0:
        report.block("独立 Python", f"{python} 不能运行：{_mask(result.stderr)}")
        return
    version = result.stdout.strip()
    report.facts["python_runtime"] = {"path": str(python), "version": version}
    if not version.startswith("3.11."):
        report.warn("独立 Python", f"{version}：包里的 wheel 是 cp311，ABI 对不上。", blocks="install")
    else:
        report.ok("独立 Python", f"{version}（{python.parent.parent.name}）")


def check_wheels(report: Report, layout: Layout, full: bool = False) -> None:
    """Both wheelhouses: the CPU one travels in the main ZIP, the cu128 one beside it."""
    found = {}
    for flavor, directory in (("cpu", layout.wheels), ("cuda", layout.wheels_cuda)):
        names = sorted(path.name for path in directory.glob("*.whl")) if directory.is_dir() else []
        if names:
            found[flavor] = names
    if not found:
        report.block("Python wheels", f"{layout.wheels} 里没有 wheel：离线安装无法进行。", blocks="install")
        report.facts["wheels"] = {"count": 0}
        return
    primary = "cpu" if "cpu" in found else next(iter(found))
    names = found[primary]
    torch = [name for name in names if name.startswith("torch-")]
    numpy = [name for name in names if name.startswith("numpy-")]
    report.facts["wheels"] = {
        "count": len(names),
        "flavors": {flavor: len(entries) for flavor, entries in found.items()},
        "flavor": primary,
        "torch": torch[:1],
        "numpy": numpy[:1],
    }
    if not torch:
        report.block("PyTorch", f"{primary} wheel 目录里没有 torch 的 wheel。", blocks="install")
    else:
        report.ok("PyTorch", torch[0] + ("" if primary == "cpu" else "（CUDA）"))
    if not numpy:
        report.block("numpy", f"{primary} wheel 目录里没有 numpy 的 wheel。", blocks="install")
    else:
        report.ok("numpy", numpy[0])
    if "cuda" in found:
        report.ok("CUDA wheel 目录", f"{len(found['cuda'])} 个 wheel（offline/python-wheels-cuda）")
    else:
        report.warn("CUDA wheel 目录", "没有 offline/python-wheels-cuda：只能用 CPU 训练。", blocks="cuda")
    def platform_ok(name: str) -> bool:
        """A wheel's platform tag: 'any' (pure Python) or a linux x86_64 tag."""
        stem = name[:-4] if name.endswith(".whl") else name
        platform = stem.split("-")[-1]
        return platform == "any" or "manylinux" in platform or "linux_x86_64" in platform

    bad = [name for name in names if not platform_ok(name)]
    if bad:
        report.block("wheel 平台", "不是本平台可安装的 wheel：" + "、".join(bad[:4]), blocks="install")
    report.ok("wheel 数量", f"{len(names)} 个（{primary}）")
    manifest = layout.manifest("dependency-manifest.json")
    expected = {entry.get("name") for entry in manifest.get("wheels", []) if entry.get("name")}
    if expected:
        unknown = sorted(set(names) - expected)
        absent = sorted(expected - set(names))
        if absent:
            report.block("wheel 清单", "清单里有、目录里没有：" + "、".join(absent[:5]), blocks="install")
        elif unknown:
            report.warn("wheel 清单", "目录里多出：" + "、".join(unknown[:5]))
        else:
            report.ok("wheel 清单", f"{len(expected)} 个与 dependency-manifest.json 一致")


def check_node(report: Report, layout: Layout) -> None:
    node = layout.node_bin
    if not node.is_file():
        report.warn("Node 运行时", f"没有离线 Node（{node}）；会寻找系统的 node ≥ 22。", blocks="install")
    else:
        result = util.run([str(node), "--version"], timeout=60)
        version = result.stdout.strip() or "?"
        report.facts["node"] = {"path": str(node), "version": version}
        if result.returncode != 0:
            report.block("Node 运行时", f"{node} 不能运行：{_mask(result.stderr)}")
        else:
            major = _version_tuple(version)[0]
            (report.ok if major >= 22 else report.block)(
                "Node 运行时", f"{version}（训练要 22 以上）", blocks="" if major >= 22 else "install")
    npm = layout.node / "bin" / "npm"
    if npm.is_file():
        report.ok("npm", str(npm))
    else:
        report.warn("npm", "离线 Node 里没有 npm；构建 JS 模拟服务器需要它。", blocks="install")
    cache = layout.npm_cache
    stamps = list(cache.rglob("*")) if cache.is_dir() else []
    if not stamps:
        report.warn("npm 缓存", f"{cache} 是空的：离线 npm ci 会失败。", blocks="install")
    else:
        report.ok("npm 缓存", f"{util.human_size(_size(cache))}")


def _size(path: Path) -> int:
    total = 0
    for entry in path.rglob("*"):
        if entry.is_file() and not entry.is_symlink():
            try:
                total += entry.stat().st_size
            except OSError:
                pass
    return total


def check_native(report: Report, layout: Layout) -> None:
    binary = layout.native_binary
    if not binary.is_file():
        report.warn("C++ 引擎", f"没有 {binary}：训练只能用 JS 引擎（较慢）。")
        report.facts["native"] = {"present": False}
        return
    info = util.elf_report(binary)
    report.facts["native"] = info
    if not info.get("elf"):
        report.block("C++ 引擎", f"{binary} 不是 ELF 程序。")
        return
    if info.get("machine") != "x86-64" or info.get("bits") != 64:
        report.block("C++ 引擎", f"架构是 {info.get('machine')}/{info.get('bits')} 位，与 x86_64 包不符。")
        return
    needed = info.get("symbol_versions", [])
    glibc = util.machine()["glibc"]
    too_new = [name for name in needed
               if name.startswith("GLIBC_") and not name.startswith("GLIBCXX_")
               and glibc and _version_tuple(name[6:]) > _version_tuple(glibc)]
    if too_new:
        report.block("C++ 引擎",
                     f"需要比本机更新的 glibc（{'、'.join(too_new)}，本机 {glibc}）：请换更新的 Fedora。",
                     blocks="train")
        return
    report.ok("C++ 引擎", f"{util.human_size(info['size'])}，要求 {'、'.join(needed[-2:]) or '无'}")
    libraries = util.ldd(binary)
    report.facts["native_libraries"] = libraries
    if libraries["missing"]:
        report.block("C++ 运行库", "缺少：" + "、".join(libraries["missing"])
                     + "（用 `dnf provides '*/<名字>'` 找到提供它的软件包）", blocks="train")
    else:
        report.ok("C++ 运行库", "动态库齐全（glibc、libstdc++、libgcc、libm 都是系统自带的）")
    if not os.access(binary, os.X_OK):
        report.warn("C++ 引擎权限", "没有执行权限；安装脚本会补上。")


def check_venv(report: Report, layout: Layout) -> None:
    python = layout.venv_python
    if not python.is_file():
        report.warn("训练环境", "还没有建好（.venv 不存在）。", blocks="train")
        report.facts["venv"] = None
        return
    probe = (
        "import json,sys\n"
        "info={'python':sys.version.split()[0],'executable':sys.executable}\n"
        "try:\n"
        " import numpy; info['numpy']=numpy.__version__\n"
        "except Exception as e: info['numpy']=None; info['numpy_error']=str(e)\n"
        "try:\n"
        " import torch\n"
        " info['torch']=torch.__version__; info['cuda_version']=torch.version.cuda\n"
        " info['cuda_available']=torch.cuda.is_available()\n"
        " if info['cuda_available']:\n"
        "  info['gpu']=torch.cuda.get_device_name(0)\n"
        "  x=torch.ones((32,32),device='cuda'); info['cuda_ok']=float((x@x).sum().item())==32768.0\n"
        "except Exception as e: info['torch']=None; info['torch_error']=str(e)\n"
        "print(json.dumps(info))\n"
    )
    result = util.run([str(python), "-c", probe], timeout=300)
    if result.returncode != 0:
        report.block("训练环境", f"探测失败：{_mask(result.stderr or result.stdout)}", blocks="train")
        return
    info = util.read_json_text(result.stdout)
    if not info:
        report.block("训练环境", f"探测输出无法解析：{_mask(result.stdout)}", blocks="train")
        return
    report.facts["venv"] = info
    if not info.get("numpy") or not info.get("torch"):
        report.block("训练环境", "numpy 或 torch 没有装上，请重新运行 scripts/install-offline.sh", blocks="train")
        return
    report.ok("训练环境", f"Python {info['python']} · numpy {info['numpy']} · torch {info['torch']}")
    if info.get("cuda_version"):
        if info.get("cuda_ok"):
            report.ok("CUDA 张量", f"{info.get('gpu')} · CUDA {info['cuda_version']}")
        elif info.get("cuda_available"):
            report.block("CUDA 张量", "cuda 可用但矩阵乘结果不对，显卡或驱动有问题。", blocks="cuda")
        else:
            report.warn("CUDA", f"torch 带 CUDA {info['cuda_version']}，但本机用不了（驱动太旧或没有 NVIDIA 显卡）。",
                        blocks="cuda")
    else:
        report.warn("CUDA", "装的是 CPU 版 torch：训练能用，但比显卡慢很多。", blocks="cuda")


def check_nvidia(report: Report) -> None:
    smi = util.which("nvidia-smi")
    if not smi:
        report.warn("NVIDIA 驱动", "没有 nvidia-smi：只能 CPU 训练（驱动由用户自备，包里不含）。", blocks="cuda")
        report.facts["nvidia"] = {"present": False}
        return
    result = util.run([smi, "--query-gpu=name,driver_version,compute_cap,memory.total",
                       "--format=csv,noheader,nounits"], timeout=30)
    text = (result.stdout or "").strip()
    if result.returncode != 0 or not text:
        report.warn("NVIDIA 驱动", f"nvidia-smi 没给出信息：{_mask(result.stderr or text)}", blocks="cuda")
        report.facts["nvidia"] = {"present": True, "ok": False}
        return
    gpus = []
    for line in text.splitlines():
        fields = [field.strip() for field in line.split(",")]
        if len(fields) < 3:
            continue
        driver = re.match(r"(\d+)\.(\d+)", fields[1])
        compute = re.match(r"(\d+)\.(\d+)", fields[2]) if fields[2] not in ("N/A", "") else None
        gpus.append({
            "name": fields[0],
            "driver": fields[1],
            "driver_ok": bool(driver) and (int(driver.group(1)), int(driver.group(2))) >= MIN_DRIVER,
            "compute": fields[2] if compute else "",
            "compute_ok": bool(compute) and int(compute.group(1)) * 10 + int(compute.group(2)) >= MIN_COMPUTE,
            "memory_mb": _int(fields[3]) if len(fields) > 3 else 0,
        })
    report.facts["nvidia"] = {"present": True, "gpus": gpus}
    for gpu in gpus:
        label = f"{gpu['name']} · 驱动 {gpu['driver']} · CC {gpu['compute'] or '?'}"
        if not gpu["driver_ok"]:
            report.warn("NVIDIA 驱动", f"{label}：cu128 需要 {MIN_DRIVER[0]}.{MIN_DRIVER[1]} 以上，只能 CPU 训练。",
                        blocks="cuda")
        elif not gpu["compute_ok"]:
            report.warn("NVIDIA 算力", f"{label}：cu128 的 kernel 要 CC {MIN_COMPUTE / 10:.1f} 以上。", blocks="cuda")
        else:
            report.ok("NVIDIA 驱动", label)


def _int(text: str) -> int:
    try:
        return int(float(text))
    except (TypeError, ValueError):
        return 0


def check_assets(report: Report, layout: Layout, full: bool = False) -> None:
    indexes = layout.asset_indexes
    for name in ("resources", "archive-index"):
        if not (indexes / name).is_file():
            report.block("资源索引", f"缺少 assets/__p3553/{name}：训练无法读取地图和车辆。", blocks="train")
    if indexes.is_dir():
        report.ok("资源索引", "assets/__p3553/resources + archive-index")
    site = layout.site
    if site.exists():
        report.ok("webclone/site", f"→ {os.path.realpath(site)}")
    else:
        report.block("webclone/site", "没有指向资源目录的链接，请运行 scripts/import-resources.sh", blocks="train")
    packs = layout.asset_packs
    if not packs.exists():
        report.block("游戏资源包", f"缺少 {packs}（需要玩家自备，见 docs/INSTALL.md）", blocks="train")
        return
    files = [path for path in packs.iterdir() if path.suffix in (".rho5", ".rho") and path.is_file()]
    total = sum(path.stat().st_size for path in files)
    report.facts["packs"] = {"files": len(files), "bytes": total, "path": os.path.realpath(packs)}
    if not files:
        report.block("游戏资源包", "assets/p3553 里没有任何 .rho5/.rho 容器", blocks="train")
        return
    report.ok("游戏资源包", f"{len(files)} 个容器 · {util.human_size(total)}（{os.path.realpath(packs)}）")
    manifest = layout.manifest("asset-manifest.json")
    entries = {entry.get("name"): entry for entry in manifest.get("files", []) if entry.get("name")}
    if not entries:
        report.warn("资源清单", "没有 asset-manifest.json，无法校验资源完整性。")
        return
    sample = files if full else _sample(files, 12)
    wrong, missing = [], []
    for path in sample:
        entry = entries.get(path.name)
        if not entry:
            continue
        if not path.is_file():
            missing.append(path.name)
        elif util.sha256_file(path) != entry.get("sha256"):
            wrong.append(path.name)
    if wrong:
        report.block("资源校验", "sha256 不符：" + "、".join(wrong[:4]) + "（版本不对，请换 p3553 资源）", blocks="train")
    elif missing:
        report.block("资源校验", "清单里有、磁盘上没有：" + "、".join(missing[:4]), blocks="train")
    else:
        scope = "全部" if full else f"抽查 {len(sample)}"
        report.ok("资源校验", f"{scope} 个容器与 asset-manifest.json 的 sha256 一致")


def _sample(files: list, count: int) -> list:
    if len(files) <= count:
        return files
    step = len(files) / count
    return [files[int(index * step)] for index in range(count)]


def check_client(report: Report, layout: Layout) -> None:
    if not (layout.client / "src" / "physics").is_dir():
        report.block("游戏前端源码", f"缺少 {layout.client}：无法构建 JS 模拟服务器。", blocks="install")
    else:
        report.ok("游戏前端源码", str(layout.client))
    if not (layout.client / "node_modules").is_dir():
        report.warn("npm 依赖", "client/node_modules 还没装（安装脚本会离线安装）。", blocks="install")
    else:
        report.ok("npm 依赖", "client/node_modules 已就位")
    bundle = layout.upstream_client / "env-server.mjs"
    if bundle.is_file():
        report.ok("JS 模拟服务器", f"{bundle.relative_to(layout.root)}")
    else:
        report.warn("JS 模拟服务器", "还没有构建（安装的最后一步会构建，或者第一次训练时构建）。", blocks="train")


def run(layout: Layout, full: bool = False) -> Report:
    report = Report()
    check_os(report)
    check_package_files(report, layout)
    check_python_runtime(report, layout)
    check_wheels(report, layout, full)
    check_node(report, layout)
    check_native(report, layout)
    check_nvidia(report)
    check_venv(report, layout)
    check_assets(report, layout, full)
    check_client(report, layout)
    report.facts["layout"] = {"root": str(layout.root), "version": layout.version()}
    return report


def gate_failures(report: Report, gate: str) -> list:
    """The failures that matter for one phase: install, cuda, train, or all of them."""
    if gate in ("", "any"):
        return report.failures
    return [check for check in report.failures if check.blocks == gate]
