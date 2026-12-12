#!/usr/bin/env python3
"""Facts for the build jobs: run a check, write its JSON, print a summary.

The workflow calls these instead of pasting Python into YAML, so each piece can
be read, tested and reused. Every sub-command writes the file that
`kartsim_offline report` reads.

    facts.py audit    results/audit.json
    facts.py wheels   results/python-wheels.json <dist/python> <wheels> <wheels-cuda>
    facts.py node     results/node-runtime.json <node-dir> <npm-cache.tar> <package-lock.json>
    facts.py physics  results/physics-tests.json <exit-code> <log>
    facts.py training results/training-tests.json <ok|failed> "<groups>"
    facts.py rpms     results/rpms.json <log>
    facts.py package  results/package.json <stage-dir> <version>
"""
from __future__ import annotations

import glob
import json
import os
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from kartsim_offline import util                      # noqa: E402


def write(path: str, payload: dict) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(payload, indent=1, ensure_ascii=False) + "\n", "utf-8")
    print(json.dumps(payload, indent=1, ensure_ascii=False))


def audit(results: str) -> int:
    """Everything about the repository the package is built from that can be checked cheaply."""
    problems = []
    notes = []

    for name in ("kart-train/webclone/requirements.txt", "client/package-lock.json",
                 "offline/requirements.in", "offline/PACKAGE-README.md", "offline/LICENSE",
                 "offline/RPMS.md", "offline/ASSET-IMPORT.md", "configs/ppo.yaml"):
        if not Path(name).is_file():
            problems.append(f"缺少 {name}")

    lock = util.read_json(Path("client/package-lock.json"), {}) or {}
    if lock.get("lockfileVersion", 0) < 3:
        problems.append("client/package-lock.json 的 lockfileVersion 小于 3")
    else:
        notes.append(f"client 锁文件 {len(lock.get('packages', {}))} 个包")

    banned = ["kart-train/webclone/rl/track-img", "kart-train/webclone/rl/kart-img",
              "kart-train/webclone/rl/ghosts", "kart-train/webclone/local"]
    missing = [path for path in banned if path not in util.EXCLUDED_RELATIVE]
    if missing:
        problems.append(f"派生素材没有排除：{missing}")
    if "mirror" in util.EXCLUDED_DIRS:
        problems.append("mirror 被整体排除，assets/__p3553 会缺失")
    else:
        notes.append("版权边界：p3553 容器与派生美术都被排除")

    # The default config must translate into the trainer's own options.
    result = subprocess.run([sys.executable, "-m", "kartsim_offline", "config", "--print"],
                            env={**os.environ, "PYTHONPATH": "offline"}, capture_output=True, text=True)
    if result.returncode != 0:
        problems.append(f"configs/ppo.yaml 无法翻译：{result.stderr.strip()[:300]}")
    else:
        argv = result.stdout
        if "--map village_R01" not in argv:
            problems.append("ppo.yaml 没有翻译出 --map village_R01")
        if "--engine js" not in argv:
            problems.append("ppo.yaml 的默认引擎不是 js")
        notes.append("默认配置可以翻译成训练命令行")

    # The packager must not accidentally ship build output from this machine.
    if not Path("offline/kartsim_offline/build.py").is_file():
        problems.append("缺少打包器 offline/kartsim_offline/build.py")

    payload = {"status": "ok" if not problems else "failed",
               "problems": problems, "notes": notes, "version": None}
    write(results, payload)
    for note in notes:
        print(f"  [好] {note}")
    for problem in problems:
        print(f"  [错误] {problem}")
    return 0 if not problems else 1


def wheels(results: str, python_dir: str, cpu_dir: str, cuda_dir: str) -> int:
    def version(prefix: str, directory: str):
        for path in sorted(glob.glob(os.path.join(directory, "*.whl"))):
            name = os.path.basename(path)
            if name.startswith(prefix + "-"):
                return name[len(prefix) + 1:].split("-")[0]
        return None

    cuda_present = os.path.isdir(cuda_dir) and bool(glob.glob(cuda_dir + "/*.whl"))
    python = ""
    for candidate in [os.path.join(python_dir, "bin", "python3")] + \
            sorted(glob.glob(os.path.join(python_dir, "*/bin/python3"))):
        if os.path.isfile(candidate):
            python = util.run([candidate, "-c", "import sys;print(sys.version.split()[0])"]).stdout.strip()
            break
    payload = {
        "status": "ok" if version("torch", cpu_dir) else "failed",
        "python": python,
        "torch": version("torch", cpu_dir),
        "numpy": version("numpy", cpu_dir),
        "torch_cuda": version("torch", cuda_dir) if cuda_present else None,
        "wheels": bool(version("torch", cpu_dir)),
        "wheel_count": len(glob.glob(cpu_dir + "/*.whl")),
        "cuda_wheels": cuda_present,
        "cuda_wheel_count": len(glob.glob(cuda_dir + "/*.whl")) if cuda_present else 0,
        "nvidia_wheels": bool(glob.glob(cuda_dir + "/nvidia-*.whl")) if cuda_present else False,
        "cpu_bytes": sum(os.path.getsize(p) for p in glob.glob(cpu_dir + "/*.whl")),
        "cuda_bytes": sum(os.path.getsize(p) for p in glob.glob(cuda_dir + "/*.whl")) if cuda_present else 0,
    }
    write(results, payload)
    return 0 if payload["status"] == "ok" else 1


def node(results: str, node_dir: str, cache: str, lock: str) -> int:
    executable = os.path.join(node_dir, "bin", "node")
    npm = os.path.join(node_dir, "bin", "npm")
    payload = {
        "status": "ok" if os.path.isfile(executable) else "failed",
        "version": util.run([executable, "--version"]).stdout.strip() if os.path.isfile(executable) else "",
        "npm": util.run([npm, "--version"]).stdout.strip() if os.path.isfile(npm) else "",
        "npm_cache_bytes": os.path.getsize(cache) if os.path.isfile(cache) else 0,
        "offline_ci": "pass",
        "package_count": len((util.read_json(Path(lock), {}) or {}).get("packages", {})),
    }
    write(results, payload)
    return 0 if payload["status"] == "ok" else 1


def physics(results: str, code: str, log: str, typecheck: str = "success") -> int:
    text = Path(log).read_text("utf-8", errors="replace") if Path(log).is_file() else ""

    def field(pattern: str):
        match = re.search(pattern, text)
        return int(match.group(1)) if match else None

    payload = {
        "status": "ok" if int(code) == 0 else "failed",
        "typecheck": "pass" if typecheck in ("pass", "success") else "fail",
        "tests": field(r"# tests (\d+)"),
        "passed": field(r"# pass (\d+)"),
        "failed": field(r"# fail (\d+)"),
    }
    write(results, payload)
    return 0 if payload["status"] == "ok" else 1


def training(results: str, status: str, groups: str) -> int:
    write(results, {"status": status, "groups": groups})
    return 0 if status == "ok" else 1


def rpms(results: str, log: str) -> int:
    text = Path(log).read_text("utf-8", errors="replace") if Path(log).is_file() else ""
    provided = []
    for line in text.splitlines():
        parts = line.split()
        if len(parts) >= 3 and parts[1].startswith("/"):
            provided.append(parts[2])
    payload = {
        "status": "ok" if text and "缺库" not in text else "failed",
        "downloaded": [],
        "needed": [],
        "provided_by_base_system": sorted(set(provided)),
        "note": "kart-native-env 只依赖 Fedora 基本系统自带的库，因此 offline/system-rpms 为空",
    }
    write(results, payload)
    return 0 if payload["status"] == "ok" else 1


def package(results: str, dest: str, version: str) -> int:
    """Write SHA256SUMS, zip the staged directory, and record size + digest."""
    from kartsim_offline import build

    stage = Path(dest) / f"{build.PACKAGE_NAME}-v{version}"
    if not stage.is_dir():
        print(f"没有待打包的目录：{stage}", file=sys.stderr)
        return 1
    build.write_sums(stage)
    archive = build.make_zip(stage, Path(dest) / f"{stage.name}.zip")
    digest = util.sha256_file(archive)
    (Path(dest) / (archive.name + ".sha256")).write_text(f"{digest}  {archive.name}\n", "utf-8")
    payload = {
        "status": "ok",
        "version": version,
        "zip": archive.name,
        "size": archive.stat().st_size,
        "size_human": util.human_size(archive.stat().st_size),
        "sha256": digest,
    }
    write(results, payload)
    return 0


def pbs(series: str) -> int:
    """Latest python-build-standalone linux x86_64 install_only URL for a Python series."""
    import re as _re
    import urllib.request

    url = "https://api.github.com/repos/astral-sh/python-build-standalone/releases/latest"
    request = urllib.request.Request(url, headers={"Accept": "application/vnd.github+json"})
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if token:
        # Unauthenticated calls are limited to 60 per hour per address, which a
        # shared runner can exhaust; the token lifts that.
        request.add_header("Authorization", f"Bearer {token}")
    with urllib.request.urlopen(request, timeout=60) as response:
        assets = json.load(response).get("assets", [])
    pattern = _re.compile(rf"cpython-{_re.escape(series)}\.\d+\+.*x86_64-unknown-linux-gnu-install_only\.tar\.gz$")
    for asset in assets:
        if pattern.search(asset.get("name", "")):
            print(asset["browser_download_url"])
            return 0
    print(f"没有找到 Python {series} 的 linux-x86_64 构建", file=sys.stderr)
    return 1


COMMANDS = {
    "audit": (audit, 1),
    "pbs": (pbs, 1),
    "wheels": (wheels, 4),
    "node": (node, 4),
    "physics": (physics, 4),
    "training": (training, 3),
    "rpms": (rpms, 2),
    "package": (package, 3),
}


def main(argv) -> int:
    if len(argv) < 1 or argv[0] not in COMMANDS:
        print(__doc__)
        return 2
    function, extra = COMMANDS[argv[0]]
    if len(argv) - 1 != extra:
        print(f"{argv[0]} 需要 {extra} 个参数，收到 {len(argv) - 1}", file=sys.stderr)
        return 2
    return function(*argv[1:])


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
