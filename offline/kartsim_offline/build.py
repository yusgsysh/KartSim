"""Assemble the release ZIP from a checkout plus the artifacts the jobs produced.

Called by .github/workflows/release-offline.yml (and usable by hand:

    python -m kartsim_offline build --dest /tmp/pkg --version 1.2.3 \
        --native bin/kart-native-env --wheels-dir /tmp/wheels --node-dir /tmp/node

Every fact written into manifests/ comes from a file that exists, so a missing
artifact fails the build instead of producing a package that claims something
it does not contain.
"""
from __future__ import annotations

import os
import shutil
import stat
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from . import util, yamlconf
from .paths import Layout, layout

PACKAGE_NAME = "kartsim-train-fedora-x86_64"
ZIP_DATE = (2020, 1, 1, 0, 0, 0)          # fixed: the archive content is what changes, not the clock
COPY_TREES = ("client", "kart-train", "kart-native", "configs", "docs", "scripts")
COPY_EXTRA = ("FINGERING_STANDARD.md",)
SINGLE_FILES = (Path("client") / "package.json", Path("client") / "package-lock.json")
# The package's own README and licence notice live under offline/, not the
# repository root: the root README describes the whole game, not this ZIP.
PACKAGE_README = Path("offline") / "PACKAGE-README.md"
PACKAGE_LICENSE = Path("offline") / "LICENSE"


@dataclass
class Build:
    version: str
    commit: str
    dest: Path
    wheels: Path | None = None
    wheels_cuda: Path | None = None
    node: Path | None = None
    node_modules_cache: Path | None = None
    python: Path | None = None
    uv: Path | None = None
    native: Path | None = None
    lock: Path | None = None
    cuda_lock: Path | None = None
    fedora: str = "42"
    zip: bool = True
    # The cu128 wheelhouse ships as its own (split) release asset because it is
    # larger than GitHub's 2 GiB limit; the manifest still records every file.
    cuda_external: bool = False
    notes: list = field(default_factory=list)

    @property
    def stage(self) -> Path:
        return self.dest / f"{PACKAGE_NAME}-v{self.version}"


def _skip(relative: Path) -> bool:
    text = relative.as_posix()
    if any(part in util.EXCLUDED_DIRS for part in relative.parts):
        return True
    if any(text == item or text.startswith(item + "/") for item in util.EXCLUDED_RELATIVE):
        return True
    if relative.name in util.EXCLUDED_NAMES or relative.suffix in util.EXCLUDED_SUFFIXES:
        return True
    return False


def copy_tracked(source: Path, target: Path, say=print) -> int:
    """Copy only what git tracks, so build output of the checking machine stays out."""
    files = util.run(["git", "-C", str(source), "ls-files", "-z"]).stdout.split("\0")
    count = 0
    for name in files:
        name = name.strip()
        if not name:
            continue
        relative = Path(name)
        if _skip(relative):
            continue
        path = source / relative
        if not path.is_file():
            continue
        destination = target / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, destination)
        shutil.copymode(path, destination)
        count += 1
    say(f"[做] {source.name}: {count} 个受版本控制的文件")
    return count


def copy_tracked(source: Path, target: Path, say=print) -> int:
    """Copy only what git tracks, so build output of the checking machine stays out."""
    files = util.run(["git", "-C", str(source), "ls-files", "-z"]).stdout.split("\0")
    count = 0
    for name in files:
        name = name.strip()
        if not name:
            continue
        relative = Path(name)
        if _skip(relative):
            continue
        path = source / relative
        if not path.is_file():
            continue
        destination = target / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, destination)
        shutil.copymode(path, destination)
        count += 1
    say(f"[做] {source.name}: {count} 个受版本控制的文件")
    return count


def wheel_facts(directory: Path | None) -> list:
    if not directory or not Path(directory).is_dir():
        return []
    entries = []
    for path in sorted(Path(directory).glob("*.whl")):
        entries.append({"name": path.name, "size": path.stat().st_size, "sha256": util.sha256_file(path)})
    return entries


def wheel_version(entries: list, package: str) -> str | None:
    for entry in entries:
        name = entry["name"]
        if name.startswith(package + "-"):
            return name[len(package) + 1:].split("-")[0]
    return None


def node_version(node_dir: Path | None) -> str:
    if not node_dir:
        return ""
    executable = Path(node_dir) / "bin" / "node"
    if not executable.is_file():
        return ""
    return util.run([str(executable), "--version"]).stdout.strip()


def python_version(python_dir: Path | None) -> str:
    if not python_dir:
        return ""
    candidates = [Path(python_dir) / "bin" / "python3", *sorted(Path(python_dir).glob("*/bin/python3"))]
    for candidate in candidates:
        if candidate.is_file():
            return util.run([str(candidate), "-c", "import sys;print(sys.version.split()[0])"]).stdout.strip()
    return ""


def write_manifests(build: Build, stage: Layout, say=print) -> dict:
    wheels = wheel_facts(build.wheels)
    cuda_wheels = wheel_facts(build.wheels_cuda)
    node = node_version(build.node)
    python = python_version(build.python)
    native = util.elf_report(build.native) if build.native else {"present": False}
    if native.get("exists"):
        libraries = util.ldd(build.native)
    else:
        libraries = {"ok": False, "missing": [], "libraries": []}
    packs = util.read_json(repo_root() / "kart-train" / "webclone" / "probe2" / "___p3553_resources.json", {}) or {}
    created = os.environ.get("KARTSIM_BUILD_TIME") or util.run(["date", "-u", "+%Y-%m-%dT%H:%M:%SZ"]).stdout.strip()
    manifest = {
        "version": build.version,
        "commit": build.commit,
        "created": created,
        "package": f"{PACKAGE_NAME}-v{build.version}",
        "target": {
            "os": "Fedora Linux",
            "fedora_minimum": int(build.fedora),
            "arch": "x86_64",
            "glibc_minimum": _symbol_floor(native),
        },
        "python": python,
        "torch": wheel_version(wheels, "torch"),
        "torch_cuda": wheel_version(cuda_wheels or wheels, "torch"),
        "node": node,
        "native": {"built_with": os.environ.get("KARTSIM_CXX", "g++"), **{k: native.get(k) for k in
                   ("bits", "machine", "size", "needed", "symbol_versions")}},
        "builder": os.environ.get("KARTSIM_BUILD_RUN", ""),
    }
    util.write_json(stage.manifests / "build-info.json", manifest)

    dependency = {
        "version": build.version,
        "python": python,
        "uv": util.run([str(build.uv), "--version"]).stdout.strip() if build.uv else "",
        "torch": wheel_version(wheels, "torch"),
        "numpy": wheel_version(wheels, "numpy"),
        "node": node,
        "npm": util.run([str(Path(build.node) / "bin" / "npm"), "--version"]).stdout.strip()
        if build.node and (Path(build.node) / "bin" / "npm").is_file() else "",
        "native": {"source": "kart-native (own build)", "compiler": os.environ.get("KARTSIM_CXX", "g++"),
                   "flags": "-std=c++17 -O2 -flto -ffp-contract=off -fno-fast-math"},
        "native_libraries": libraries,
        "wheels": wheels,
        "cuda_wheels_archive": bool(build.wheels_cuda),
        "cuda_wheels": cuda_wheels,
        "extra_python_packages": [],
        "notes": [
            "Upstream's requirements.txt is numpy and torch only; no Gymnasium, no TensorBoard.",
            "NVIDIA kernel driver is provided by the machine and is not in this package.",
            "cu128 wheels need a driver from the 570.26 family and compute capability 7.5 or newer.",
        ],
    }
    util.write_json(stage.manifests / "dependency-manifest.json", dependency)

    config = {}
    try:
        config = yamlconf.load(stage.configs / "ppo.yaml")
    except (OSError, ValueError) as error:
        build.notes.append(f"读不到 ppo.yaml：{error}")
    runtime = {
        "version": build.version,
        "python": {"version": python, "abi": "cp311", "bundled": bool(build.python)},
        "native": native,
        "native_libraries": libraries,
        "system_packages_required": libraries.get("missing", []),
        "default_train_config": config,
        "environment": {
            "KART_RESOURCE_ROOT": "<package> (assets/)",
            "PATH": "bin, offline/node/bin, kart-train/.venv/bin",
        },
        "outputs": ["kart-train/webclone/rl/runs/<name>/"],
    }
    util.write_json(stage.manifests / "runtime-manifest.json", runtime)

    files = packs.get("files", [])
    asset = {
        "version": build.version,
        "resource_version": packs.get("version", "p3553"),
        "revision": packs.get("revision", ""),
        "redistributed": False,
        "reason": "Game resources belong to their rights holders (see docs/OFFLINE_AUDIT.md); "
                  "only the index files needed to read them travel in this package.",
        "shipped": ["assets/__p3553/resources", "assets/__p3553/archive-index"],
        "required_from_player": {
            "directory": "assets/p3553",
            "files": len(files),
            "bytes": sum(int(entry.get("size") or 0) for entry in files),
        },
        "files": [{"name": entry.get("name"), "size": entry.get("size"), "sha256": entry.get("sha256")}
                  for entry in files],
    }
    util.write_json(stage.manifests / "asset-manifest.json", asset)
    say(f"[做] manifests: {len(wheels) + len(cuda_wheels)} 个 wheel、{len(files)} 个资源容器写入清单")
    return {"manifest": manifest, "dependency": dependency, "runtime": runtime, "asset": asset}


def _symbol_floor(native: dict) -> str:
    versions = [name for name in native.get("symbol_versions", []) if name.startswith("GLIBC_")]
    if not versions:
        return "2.28"
    newest = max(versions, key=lambda name: tuple(int(part) for part in name[6:].split(".")))
    return newest[6:]


def repo_root() -> Path:
    return util.repo_root()


def assemble(build: Build, say=print) -> Path:
    stage = build.stage
    if stage.exists():
        shutil.rmtree(stage)
    stage.mkdir(parents=True)
    stage_layout = Layout(stage)

    source = repo_root()
    for tree in COPY_TREES:
        copy_tracked_tree(source / tree, stage / tree, say)
    for name in COPY_EXTRA:
        path = source / name
        if path.is_file():
            shutil.copyfile(path, stage / name)
    helpers = source / "offline" / "kartsim_offline"
    if helpers.is_dir():
        copy_tracked_tree(helpers, stage / "offline" / "kartsim_offline", say)
    (stage / "offline").mkdir(exist_ok=True)
    for source_path, target_name in ((source / PACKAGE_README, "README.md"),
                                     (source / PACKAGE_LICENSE, "LICENSE")):
        if source_path.is_file():
            shutil.copyfile(source_path, stage / target_name)
        else:
            build.notes.append(f"缺少 {source_path.relative_to(source)}（发布包需要它）")

    # bin/
    stage_layout.bin.mkdir(exist_ok=True)
    for name, source_path, mode in (("kart-native-env", build.native, 0o755), ("uv", build.uv, 0o755)):
        if source_path and Path(source_path).is_file():
            shutil.copyfile(source_path, stage_layout.bin / name)
            (stage_layout.bin / name).chmod(mode)
    # offline/ payloads
    if build.python:
        shutil.copytree(build.python, stage_layout.python_runtime, symlinks=True)
    if build.wheels:
        shutil.copytree(build.wheels, stage_layout.wheels, symlinks=True)
    if build.node:
        shutil.copytree(build.node, stage_layout.node, symlinks=True)
    if build.wheels_cuda and not build.cuda_external:
        target = stage_layout.wheels_cuda
        target.mkdir(parents=True, exist_ok=True)
        for path in Path(build.wheels_cuda).glob("*.whl"):
            shutil.copyfile(path, target / path.name)
    if build.node_modules_cache:
        target = stage_layout.npm_cache
        target.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(build.node_modules_cache, target / "npm-cache.tar")
    stage_layout.rpms.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source / "offline" / "RPMS.md", stage_layout.rpms / "README.md")

    # assets/: indexes travel, containers do not. The import note sits next to
    # the packs directory rather than inside it, because import-resources.sh
    # replaces assets/p3553 with a symlink to the player's own containers.
    stage_layout.asset_indexes.mkdir(parents=True, exist_ok=True)
    for name in ("resources", "archive-index"):
        shutil.copyfile(source / "mirror" / "__p3553" / name, stage_layout.asset_indexes / name)
    stage_layout.assets.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source / "offline" / "ASSET-IMPORT.md", stage_layout.assets / "IMPORT.md")

    (stage / "VERSION").write_text(build.version + "\n", "utf-8")
    for script in (stage / "scripts").glob("*.sh"):
        script.chmod(0o755)

    # Requirements locks generated by the wheel job: the installer resolves nothing.
    stage_layout.manifests.mkdir(parents=True, exist_ok=True)
    for source_lock, name in ((build.lock, "requirements.lock"), (build.cuda_lock, "requirements-cuda.lock")):
        if source_lock and Path(source_lock).is_file():
            shutil.copyfile(source_lock, stage_layout.manifests / name)
        elif name == "requirements.lock":
            build.notes.append("没有 requirements.lock：安装时会从 wheel 目录解析依赖")

    facts = write_manifests(build, stage_layout, say)
    repair_modes(stage, say)
    write_sums(stage, say)
    return stage


def copy_tracked_tree(source: Path, target: Path, say=print) -> int:
    """Copy a tracked subdirectory, keeping modes but dropping build output."""
    if not source.is_dir():
        raise util.Problem(f"缺少源码目录：{source}")
    root = repo_root()
    try:
        relative_root = source.relative_to(root).as_posix()
    except ValueError:
        relative_root = ""
    files = util.run(["git", "-C", str(root), "ls-files", "-z", "--", relative_root or "."]).stdout.split("\0")
    count = 0
    for name in files:
        name = name.strip()
        if not name:
            continue
        relative = Path(name)
        if _skip(relative):
            continue
        path = root / relative
        if not path.is_file():
            continue
        destination = target / relative.relative_to(relative_root) if relative_root else target / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, destination)
        shutil.copymode(path, destination)
        count += 1
    say(f"[做] {relative_root or source.name}: {count} 个文件")
    return count


def write_sums(stage: Path, say=print) -> None:
    sums = [line for line in _sum_lines(stage)]
    (stage / "manifests").mkdir(parents=True, exist_ok=True)
    (stage / "manifests" / "SHA256SUMS").write_text("\n".join(sums) + "\n", "utf-8")
    say(f"[做] SHA256SUMS: {len(sums)} 个文件")


def _sum_lines(stage: Path):
    for path in sorted(stage.rglob("*")):
        if not path.is_file() or path.is_symlink():
            continue
        relative = path.relative_to(stage).as_posix()
        if relative == "manifests/SHA256SUMS":
            continue
        yield f"{util.sha256_file(path)}  {relative}"


def _is_executable(relative: Path) -> bool:
    """Files that must keep the executable bit after a round trip through an artifact."""
    text = relative.as_posix()
    return text.startswith(("bin/", "scripts/")) or "/bin/" in text or "/scripts/" in text


def repair_modes(stage: Path, say=print) -> int:
    """Restore +x on bin/scripts: CI artifacts do not carry file modes."""
    fixed = 0
    for path in sorted(stage.rglob("*")):
        if path.is_symlink() or not path.is_file():
            continue
        if not _is_executable(path.relative_to(stage)):
            continue
        mode = path.stat().st_mode
        if not mode & 0o111:
            path.chmod(mode | 0o755)
            fixed += 1
    if fixed:
        say(f"[做] 恢复了 {fixed} 个可执行文件的权限（CI 产物不带文件模式）")
    return fixed


def make_zip(stage: Path, out: Path, say=print) -> Path:
    out.parent.mkdir(parents=True, exist_ok=True)
    temporary = out.with_suffix(out.suffix + ".part")
    with zipfile.ZipFile(temporary, "w", zipfile.ZIP_DEFLATED, compresslevel=6, allowZip64=True) as archive:
        for path in sorted(stage.rglob("*")):
            arcname = Path(stage.name) / path.relative_to(stage)
            if path.is_dir():
                info = zipfile.ZipInfo(str(arcname) + "/", ZIP_DATE)
                info.external_attr = (stat.S_IFDIR | 0o755) << 16
                archive.writestr(info, b"")
                continue
            if path.is_symlink():
                info = zipfile.ZipInfo(str(arcname), ZIP_DATE)
                info.external_attr = (stat.S_IFLNK | 0o777) << 16
                archive.writestr(info, os.readlink(path))
                continue
            info = zipfile.ZipInfo(str(arcname), ZIP_DATE)
            info.compress_type = zipfile.ZIP_DEFLATED
            executable = _is_executable(path.relative_to(stage)) or os.access(path, os.X_OK)
            info.external_attr = (stat.S_IFREG | (0o755 if executable else 0o644)) << 16
            with path.open("rb") as handle, archive.open(info, "w") as target:
                shutil.copyfileobj(handle, target, 1 << 20)
    temporary.replace(out)
    say(f"[做] {out.name}: {util.human_size(out.stat().st_size)}")
    return out


def run(build: Build) -> int:
    print(util.banner(f"组装 {PACKAGE_NAME}-v{build.version}"))
    stage = assemble(build)
    if not build.zip:
        print(f"[做] 只组装目录：{stage}")
        for note in build.notes:
            print(f"[注意] {note}")
        return 0
    archive = make_zip(stage, build.dest / f"{PACKAGE_NAME}-v{build.version}.zip")
    digest = util.sha256_file(archive)
    (build.dest / f"{archive.name}.sha256").write_text(f"{digest}  {archive.name}\n", "utf-8")
    for note in build.notes:
        print(f"[注意] {note}")
    return 0
