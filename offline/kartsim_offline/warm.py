"""Prepare the parts of the trainer that are built locally, without the network.

The trainer needs two things that are built rather than shipped:

  1. webclone/KartSim-src — a build copy of client/ (upstream_src.sync does it).
  2. the bundles (env-server.mjs and friends) made from that copy with esbuild,
     which comes with the npm packages installed from the offline cache.

This module does exactly the part of kart-train/webclone/rl/train.py:prepare()
that does not need game resources. It imports the trainer so the source file
list comes from there instead of being repeated, and it deliberately does not
modify any upstream file.

A map's track file still has to be extracted from the game containers on the
first training of that map; that runs inside the trainer and needs assets/.
"""
from __future__ import annotations

import shutil
import sys
from pathlib import Path

from . import util
from .paths import Layout

ENTRIES = ("env-server", "rho-extract", "ksv-info", "ksv-graft", "ksv-merge", "track-info")
# Files the bundles expect next to the client sources. setup_env.py places them
# the same way; the package keeps the sources under webclone/ instead of copying
# them at install time.
PLACED = {
    "esbuild-bench.mjs": "bench",
    "practiceV1-param.xml": "evidence",
    "result_r01.ksv": "evidence",
}


def _import_trainer(layout: Layout):
    rl = str(layout.rl)
    if rl not in sys.path:
        sys.path.insert(0, rl)
    import train  # noqa: PLC0415 — deliberately late: needs the venv's numpy/torch
    return train


def sync_sources(layout: Layout, say=print) -> bool:
    """Make webclone/KartSim-src/client the current copy of client/, with the project's patches.

    The bench sources (kartenv.ts and friends) expect the changes kept in
    webclone/upstream/*.patch — starting an obstacle phase, static track layers,
    and so on. setup_env.py applies them the same way.
    """
    webclone = str(layout.webclone)
    if webclone not in sys.path:
        sys.path.insert(0, webclone)
    import upstream_src

    source = upstream_src.repository(layout.kart_train)
    if source is None:
        say(f"[警告] {layout.client} 不像 KartSim 的 client/，跳过源码同步。")
        return False
    if upstream_src.present(layout.upstream, source):
        say("[好] 游戏前端源码的构建副本是最新的")
        changed = False
    else:
        mark, written, removed = upstream_src.sync(source, layout.upstream)
        say(f"[做] 已从 client/ 同步到 webclone/KartSim-src（{written} 个文件有变化，{removed} 个删除，版本 {mark[:7]}）")
        changed = True
    apply_patches(layout, upstream_src, say)
    return changed


def apply_patches(layout: Layout, upstream_src, say=print) -> None:
    """Apply every webclone/upstream/*.patch; a patch that no longer fits is fatal.

    A build copy without them bundles a trainer whose imports do not resolve
    (the bench sources call the functions the patches add), so this must not be
    skipped or silently tolerated.
    """
    for patch in sorted((layout.webclone / "upstream").glob("*.patch")):
        state = upstream_src.apply_patch(layout.upstream, patch.read_text("utf-8"))
        if state == "done":
            say(f"[做] 已打上改动 {patch.name}")
        elif state == "applied":
            say(f"[好] 改动 {patch.name} 已存在")
        else:
            raise util.Problem(
                f"改动 {patch.name} 打不上（{state}）：客户端源码已经不是它期待的样子。\n"
                "这通常意味着仓库里的 client/ 变了；需要把 webclone/upstream/ 里对应的补丁更新到新代码上。"
            )


def place(layout: Layout, client: Path, say=print) -> None:
    """Copy the few loose files the bundles read into the build copy."""
    for name, folder in PLACED.items():
        source = layout.webclone / folder / name
        target = client / name
        if not source.is_file():
            if name == "result_r01.ksv":
                say("[警告] 没有 result_r01.ksv：训练照常，但不会保存幽灵录像（--evolution 会自动关闭）。")
                continue
            raise util.Problem(f"缺少 {source}：训练需要它，包不完整。")
        if target.exists() and target.read_bytes() == source.read_bytes():
            continue
        shutil.copyfile(source, target)


def link_modules(layout: Layout, client: Path, say=print) -> None:
    """Give the build copy the npm packages that were installed in client/.

    Upstream's setup_env runs `npm ci` inside the build copy itself. The package
    installs them once in client/ (the source) and links them here, so there is
    one copy and one offline cache to verify. Node resolves through the symlink
    exactly as it would through a real folder.
    """
    target = client / "node_modules"
    source = layout.client / "node_modules"
    if target.exists() or target.is_symlink():
        return
    if not source.is_dir():
        raise util.Problem("client/node_modules 还没装：请先运行 ./scripts/install-offline.sh（或 npm ci）")
    relative = Path(*([".."] * 4)) / "client" / "node_modules"
    target.symlink_to(relative, target_is_directory=True)
    say(f"[做] {target.relative_to(layout.root)} → {relative}")


def bundle(layout: Layout, say=print) -> None:
    """Copy the bench sources into the build copy and bundle the entries with esbuild."""
    train = _import_trainer(layout)
    client = train.CLIENT
    if not client.is_dir():
        raise util.Problem(f"构建副本不存在：{client}")
    place(layout, client, say)
    link_modules(layout, client, say)
    for name in train.SOURCES:
        source, target = train.BENCH / name, client / name
        if not target.exists() or source.read_bytes() != target.read_bytes():
            shutil.copyfile(source, target)
    race_format = layout.webclone / "race" / "race-format.mjs"
    if race_format.is_file():
        target = client / "race-format.mjs"
        if not target.exists() or target.read_bytes() != race_format.read_bytes():
            shutil.copyfile(race_format, target)
    node = layout.node_bin if layout.node_bin.is_file() else Path(shutil.which("node") or "node")
    if not Path(str(node)).exists():
        raise util.Problem("没有 Node 运行时：无法构建 JS 模拟服务器。")
    built = []
    for entry in ENTRIES:
        target = client / f"{entry}.mjs"
        stale = (not target.exists()
                 or target.stat().st_mtime < max((client / name).stat().st_mtime for name in train.SOURCES))
        if not stale:
            continue
        result = util.run([str(node), "esbuild-bench.mjs", f"{entry}.ts", f"{entry}.mjs"], cwd=client, timeout=900)
        if result.returncode != 0:
            raise util.Problem(f"构建 {entry}.mjs 失败：\n{(result.stdout + result.stderr).strip()[-1500:]}")
        built.append(entry)
    say("[好] JS 模拟服务器已构建：" + (", ".join(built) if built else "无需重建"))


def profiles(layout: Layout, say=print) -> bool:
    """kart-profiles.json depends on the game resources; make it when they are there."""
    train = _import_trainer(layout)
    try:
        train.ensure_kart_profiles()
    except (OSError, RuntimeError, SystemExit) as error:
        say(f"[警告] 车辆配置暂时无法从游戏资源读取（{error}）；第一次训练时会再试。")
        return False
    say("[好] 车辆配置 kart-profiles.json 已就绪")
    return True


def run(layout: Layout, skip_profiles: bool = False) -> int:
    say = lambda text: print(text, flush=True)  # noqa: E731
    print(util.banner("构建训练用的 JS 模拟服务器"))
    changed = sync_sources(layout, say)
    bundle(layout, say)
    if not skip_profiles:
        profiles(layout, say)
    state = layout.state()
    state["warmed"] = util.machine()
    state["sources_synced"] = bool(changed) or state.get("sources_synced", False)
    layout.save_state(state)
    return 0
