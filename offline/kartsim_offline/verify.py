"""Integrity check of an unpacked package: SHA256SUMS, manifests and the parts that matter.

`scripts/verify-package.sh` runs this first. It never touches the network and
never writes outside logs, so it is safe to run on the target machine before
installing anything.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from . import util
from .paths import Layout

# Present only after installation or training: never part of the shipped digest list.
MUTABLE = ("kart-train/.venv", "kart-train/webclone/KartSim-src", "client/node_modules",
           "kart-train/webclone/rl/runs", "kart-train/webclone/local", "offline/install-state.json",
           "offline/logs", "logs")


@dataclass
class Result:
    checked: int = 0
    failures: list = field(default_factory=list)
    warnings: list = field(default_factory=list)

    def fail(self, text):
        self.failures.append(text)

    def warn(self, text):
        self.warnings.append(text)

    def exit_code(self):
        return 1 if self.failures else 0


def parse_sums(path: Path) -> list:
    entries = []
    for number, line in enumerate(path.read_text("utf-8").splitlines(), 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        digest, _, name = line.partition("  ")
        if len(digest) != 64 or not name:
            raise util.Problem(f"{path} 第 {number} 行不是 sha256sum 格式。")
        entries.append((digest.strip(), name.strip()))
    return entries


def verify_checksums(layout: Layout, result: Result, quiet: bool = False) -> None:
    sums = layout.manifests / "SHA256SUMS"
    if not sums.is_file():
        result.fail(f"缺少 {sums.relative_to(layout.root)}")
        return
    entries = parse_sums(sums)
    for digest, name in entries:
        path = layout.root / name
        if not path.is_file():
            # A wheel directory that was shipped as a separate archive is checked
            # by its own digest file; say so instead of calling it corrupt.
            result.fail(f"缺少文件：{name}")
            continue
        actual = util.sha256_file(path)
        result.checked += 1
        if actual != digest:
            result.fail(f"sha256 不符：{name}")
        elif not quiet:
            print(f"  好  {name}", flush=True)


def verify_extra_files(layout: Layout, result: Result) -> None:
    """Files that are neither listed nor obviously created locally."""
    sums = layout.manifests / "SHA256SUMS"
    if not sums.is_file():
        return
    listed = {name for _, name in parse_sums(sums)}
    for path in layout.root.rglob("*"):
        if not path.is_file() or path.is_symlink():
            continue
        relative = path.relative_to(layout.root).as_posix()
        if relative in listed or any(relative == item or relative.startswith(item + "/") for item in MUTABLE):
            continue
        if relative.startswith(("offline/python-wheels", "offline/node", "offline/python/")):
            continue                       # covered by their own digest files        result.warn(f"清单里没有这个文件：{relative}")


def verify_manifests(layout: Layout, result: Result) -> None:
    required = ["build-info.json", "dependency-manifest.json", "runtime-manifest.json", "asset-manifest.json"]
    for name in required:
        path = layout.manifests / name
        if not path.is_file():
            result.fail(f"缺少 manifests/{name}")
        elif util.read_json(path) is None:
            result.fail(f"manifests/{name} 不是合法 JSON")
    build = layout.build_info()
    version = layout.version()
    if build.get("version") and version not in ("unknown", build["version"]):
        result.fail(f"VERSION（{version}）与 build-info.json（{build['version']}）不一致")
    if not build.get("commit"):
        result.warn("build-info.json 没有记录 git commit")
    minimum = build.get("minimum_fedora")
    release = util.read_os_release()
    fedora = util.fedora_version(release)
    if fedora is not None and minimum:
        if fedora < int(minimum):
            result.warn(f"这个包按 Fedora ≥ {minimum} 构建，本机是 Fedora {fedora}")
    deps = layout.manifest("dependency-manifest.json")
    for key in ("python", "torch", "node", "native"):
        if key not in deps:
            result.warn(f"dependency-manifest.json 没有 {key} 的版本记录")


def verify_wheels(layout: Layout, result: Result) -> None:
    """Wheels must match dependency-manifest.json; the CUDA wheelhouse is optional."""
    manifest = layout.manifest("dependency-manifest.json")
    groups = (("wheels", layout.wheels, True), ("cuda_wheels", layout.wheels_cuda, False))
    any_group = False
    for key, directory, required in groups:
        entries = manifest.get(key) or []
        if not entries:
            continue
        any_group = True
        if not required and not directory.exists():
            result.warn(f"{key}：{directory.relative_to(layout.root)} 没有下载（CUDA 是单独的分卷，只用 CPU 时不需要）")
            continue
        missing = 0
        for entry in entries:
            name, digest = entry.get("name"), entry.get("sha256")
            path = directory / name if name else None
            if not path or not path.is_file():
                missing += 1
                continue
            if digest and util.sha256_file(path) != digest:
                result.fail(f"wheel 校验失败：{name}")
        present = len(list(directory.glob("*.whl"))) if directory.is_dir() else 0
        if missing:
            message = (f"{missing} 个 {key} 不在 {directory.relative_to(layout.root)}"
                       f"（共记录 {len(entries)} 个，目录里有 {present} 个）")
            if required:
                result.fail(message)
            else:
                result.warn(message)
        else:
            result.checked += present
    if not any_group:
        result.fail("dependency-manifest.json 里没有 wheel 清单")


def run(layout: Layout, extra: bool = False, quiet: bool = False) -> Result:
    result = Result()
    print(util.banner("校验包完整性"))
    verify_manifests(layout, result)
    print("  清单：manifests/*.json 已读取", flush=True)
    verify_checksums(layout, result, quiet)
    print(f"  已校验 {result.checked} 个文件的 sha256", flush=True)
    verify_wheels(layout, result)
    verify_wheels_dir_sums(layout, result)
    if extra:
        verify_extra_files(layout, result)
    return result


def verify_wheels_dir_sums(layout: Layout, result: Result) -> None:
    """offline/checksums/*.sha256 for the parts that ship as their own archive."""
    for path in sorted((layout.checksums).glob("*.sha256")) if layout.checksums.is_dir() else []:
        try:
            entries = parse_sums(path)
        except (util.Problem, OSError) as error:
            result.fail(f"{path.name}：{error}")
            continue
        for digest, name in entries:
            target = layout.root / name
            if not target.exists() and (layout.wheels / Path(name).name).exists():
                target = layout.wheels / Path(name).name
            if not target.exists():
                result.warn(f"{path.name} 记的 {name} 不在包里")
                continue
            if util.sha256_file(target) != digest:
                result.fail(f"{path.name}：{name} 的 sha256 不符")
