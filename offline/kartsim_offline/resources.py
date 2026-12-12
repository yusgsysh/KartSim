"""Import the game resources the trainer needs, without copying or shipping them.

The trainer reads `webclone/site/{__p3553,p3553}`. `__p3553` (the two small
index files) travels in this package; `p3553` (about 3.5 GiB of game
containers) does not, because it belongs to the game's rights holders.

So this module points the package at containers the player already has — from
their own KartSim checkout, from `fetch_packs.py`, or from kartweb.app — checks
each one against the sha256 recorded in manifests/asset-manifest.json, and links
the directory in place. The link is a symlink by default so the 3.5 GiB is not
duplicated; `--copy` copies instead.

A git checkout that has not run `git lfs pull` holds 130-byte pointer files
instead of containers. That is detected and reported as such, because the
symptom further down (a track that cannot be read) is much harder to read.
"""
from __future__ import annotations

import os
import shutil
from pathlib import Path

from . import util
from .paths import Layout

POINTER = b"version https://git-lfs.github.com/spec"
SUFFIXES = (".rho5", ".rho")


def find_packs(source: Path) -> Path:
    """Accept .../mirror, .../mirror/p3553 or .../webclone/site."""
    source = Path(source).expanduser()
    for candidate in (source, source / "p3553", source / "site" / "p3553", source / "mirror" / "p3553"):
        if candidate.is_dir() and any(candidate.glob("*.rho*")):
            return candidate.resolve()
    raise util.Problem(
        f"{source} 里没有 p3553 资源容器。请指向 KartSim 检出的 mirror/ 目录，"
        "或者已经下好的 p3553/ 目录。"
    )


def pointer_files(directory: Path) -> list:
    """Files that are git-lfs pointers rather than their real content."""
    found = []
    for path in sorted(directory.glob("*")):
        if path.suffix not in SUFFIXES or not path.is_file():
            continue
        try:
            with path.open("rb") as handle:
                if handle.read(len(POINTER)) == POINTER:
                    found.append(path.name)
        except OSError:
            continue
    return found


def verify(directory: Path, manifest: dict, full: bool) -> dict:
    entries = {entry.get("name"): entry for entry in manifest.get("files", []) if entry.get("name")}
    present = {path.name: path for path in directory.glob("*") if path.suffix in SUFFIXES and path.is_file()}
    pointers = pointer_files(directory)
    report = {
        "directory": str(directory),
        "expected": len(entries),
        "present": len(present),
        "missing": sorted(set(entries) - set(present)),
        "pointers": pointers,
        "checked": 0,
        "wrong": [],
        "bytes": sum(path.stat().st_size for path in present.values()),
    }
    if not entries:
        return report
    names = sorted(set(entries) & set(present))
    if not full and len(names) > 24:
        step = len(names) / 24
        names = [names[int(index * step)] for index in range(24)]
    wrong = []
    for name in names:
        expected = entries[name].get("sha256")
        if expected and util.sha256_file(present[name]) != expected:
            wrong.append(name)
        report["checked"] += 1
    report["wrong"] = wrong
    return report


def link(layout: Layout, directory: Path, copy: bool = False) -> dict:
    """Point assets/p3553 at the containers and webclone/site at assets/."""
    destination = layout.asset_packs
    if destination.is_symlink():
        destination.unlink()
    elif destination.is_dir():
        leftovers = [path for path in destination.iterdir()]
        if leftovers:
            if not copy:
                raise util.Problem(
                    f"{destination} 里已经有文件了。想换成 {directory}，先删掉它，"
                    "或者加 --copy 让脚本覆盖。"
                )
            shutil.rmtree(destination)
        else:
            destination.rmdir()
    destination.parent.mkdir(parents=True, exist_ok=True)
    if copy:
        util.run(["cp", "-a", str(directory) + "/.", str(destination)], check=True)
        mode = "copy"
    else:
        destination.symlink_to(directory, target_is_directory=True)
        mode = "symlink"
    site = layout.site
    if site.is_symlink():
        site.unlink()
    elif site.exists():
        raise util.Problem(f"{site} 已存在且不是链接；请先移走它。")
    site.parent.mkdir(parents=True, exist_ok=True)
    # Relative to the folder that holds the link (kart-train/webclone), so
    # ../../assets is <package>/assets. One ".." too many lands outside the
    # package and every later step fails with a missing resources index.
    site.symlink_to(Path("../../assets"), target_is_directory=True)
    check = site / "__p3553" / "resources"
    if not check.is_file():
        raise util.Problem(
            f"链接建好了，但 {check} 读不到（指向 {site.resolve() if site.exists() else '不存在的目录'}）。\n"
            "请确认 assets/__p3553/resources 还在包里。"
        )
    return {"mode": mode, "packs": str(destination), "source": str(directory), "site": str(site)}


def run(layout: Layout, source: Path | None, full: bool, copy: bool, check_only: bool) -> int:
    manifest = layout.manifest("asset-manifest.json")
    if not manifest:
        raise util.Problem("缺少 manifests/asset-manifest.json，无法校验资源。")
    if source is None:
        # Re-verify what is already linked.
        source = layout.asset_packs if layout.asset_packs.exists() else None
        if source is None:
            raise util.Problem("还没有导入资源。用法：./scripts/import-resources.sh --mirror /你的/KartSim/mirror")
    directory = find_packs(Path(source))
    print(util.banner("检查游戏资源"))
    report = verify(directory, manifest, full)
    print(f"  目录：{directory}")
    print(f"  容器：{report['present']}/{report['expected']} 个 · {util.human_size(report['bytes'])}")
    if report["pointers"]:
        raise util.Problem(
            f"{len(report['pointers'])} 个文件是 git-lfs 指针而不是资源本体"
            f"（例如 {report['pointers'][0]}，只有一百多字节）。\n"
            "在那个 KartSim 检出里先运行：git lfs install && git lfs pull --include='mirror/p3553/**'\n"
            "或者用 kart-train/webclone/fetch_packs.py 下载。"
        )
    if report["missing"]:
        print(f"  [警告] 缺 {len(report['missing'])} 个容器（例如 {report['missing'][0]}）；"
              "缺的图训练时会报错，其它图不受影响。")
    if report["wrong"]:
        raise util.Problem(
            "这些容器的 sha256 与资源清单不符（版本不对）：" + "、".join(report["wrong"][:5])
            + "\n请用 p3553 版本的资源（清单见 manifests/asset-manifest.json）。"
        )
    scope = "全部" if full else f"抽查 {report['checked']} 个"
    print(f"  [好] {scope}容器的 sha256 与资源清单一致")
    if check_only:
        return 0
    info = link(layout, directory, copy=copy)
    state = layout.state()
    state["resources"] = {**info, "verified": scope, "files": report["present"], "bytes": report["bytes"],
                          "manifest_revision": manifest.get("revision", "")}
    layout.save_state(state)
    print(f"  [做] assets/p3553 → {info['source']}（{info['mode']}）")
    print(f"  [做] kart-train/webclone/site → assets/")
    print("  [好] 资源已就位；训练时 trainer 会自行抽取用到的地图。")
    return 0


def summary(layout: Layout) -> dict:
    packs = layout.asset_packs
    if not packs.exists():
        return {"present": False}
    files = [path for path in packs.glob("*") if path.suffix in SUFFIXES and path.is_file()]
    return {"present": bool(files), "files": len(files),
            "bytes": sum(path.stat().st_size for path in files),
            "source": os.path.realpath(packs)}
