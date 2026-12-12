"""Small shared helpers: package layout, hashing, subprocess and reporting."""
from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
from pathlib import Path

# Directory names that are never part of a package: created by setup, training
# or the test suite on the machine that builds or runs it.
EXCLUDED_DIRS = {
    ".git", ".venv", "node_modules", "__pycache__", ".cache", ".tools", "logs",
    "site", "KartSim-src", "local", "runs", "state", "pack", "dist", "dist-ai",
    "build", ".vite", "_probe", ".mypy_cache", ".pytest_cache", ".ruff_cache",
}
# Derived game art: the panel and the map viewer show it, headless training
# never reads it, and it is copyrighted material (see docs/OFFLINE_AUDIT.md).
EXCLUDED_RELATIVE = {
    "kart-train/webclone/rl/track-img",
    "kart-train/webclone/rl/kart-img",
    "kart-train/webclone/rl/ghosts",
    "kart-train/webclone/rl/for-game",
    "kart-train/webclone/local",
    "kart-train/webclone/state.json",
    # A game recording used only as the appearance of exported ghosts; it is
    # someone else's content, so it is not redistributed. Training unaffected.
    "kart-train/webclone/evidence/result_r01.ksv",
}
EXCLUDED_NAMES = {"Thumbs.db", "desktop.ini", ".DS_Store"}
EXCLUDED_SUFFIXES = {".pyc", ".pyo", ".log", ".bak", ".tmp", ".part"}


class Problem(RuntimeError):
    """A blocking problem the operator has to fix; the message is the report."""


def package_root() -> Path:
    """The release package root (or the repository root when run from a checkout)."""
    override = os.environ.get("KARTSIM_PKG_ROOT")
    if override:
        return Path(override).resolve()
    return Path(__file__).resolve().parents[2]


def repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def sha256_file(path: Path, chunk: int = 1 << 20) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        while True:
            block = handle.read(chunk)
            if not block:
                break
            digest.update(block)
    return digest.hexdigest()


def human_size(size: float) -> str:
    for unit in ("B", "KiB", "MiB", "GiB"):
        if size < 1024 or unit == "GiB":
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} GiB"


def read_json(path: Path, default=None):
    try:
        return json.loads(Path(path).read_text("utf-8"))
    except (OSError, ValueError):
        return default


def read_json_text(text: str, default=None):
    """Parse JSON that a child process printed as its last line."""
    for line in reversed((text or "").strip().splitlines()):
        try:
            return json.loads(line)
        except ValueError:
            continue
    return default


def write_json(path: Path, value, *, sort: bool = False) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(value, indent=1, sort_keys=sort, ensure_ascii=False) + "\n", "utf-8")
    temporary.replace(path)


def run(command, cwd=None, env=None, timeout=None, check=False):
    """Run a command and return the completed process; never raises for a non-zero exit."""
    if isinstance(command, str):
        command = ["sh", "-c", command]
    command = [str(part) for part in command]
    try:
        result = subprocess.run(
            command, cwd=str(cwd) if cwd else None, env=env, timeout=timeout,
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            stdin=subprocess.DEVNULL,
        )
    except (OSError, subprocess.SubprocessError) as error:
        result = subprocess.CompletedProcess(command, 127, "", f"{type(error).__name__}: {error}")
    if check and result.returncode != 0:
        raise Problem(f"命令失败（{result.returncode}）：{' '.join(command)}\n{result.stdout}{result.stderr}")
    return result


def which(name: str) -> str | None:
    return shutil.which(name)


def machine() -> dict:
    """What this computer is, for the report and for the manifest."""
    return {
        "os": platform.system(),
        "release": read_os_release(),
        "kernel": platform.release(),
        "arch": platform.machine(),
        "python": platform.python_version(),
        "cpus": os.cpu_count(),
        "memory_mb": memory_mb(),
        "glibc": glibc_version(),
    }


def read_os_release() -> dict:
    values = {}
    try:
        for line in Path("/etc/os-release").read_text("utf-8").splitlines():
            if "=" in line and not line.startswith("#"):
                key, _, value = line.partition("=")
                values[key] = value.strip().strip('"')
    except OSError:
        pass
    return values


def glibc_version() -> str:
    """The glibc of this machine, as '2.44'; '' when it cannot be read."""
    try:
        output = subprocess.run(["getconf", "GNU_LIBC_VERSION"], capture_output=True, text=True,
                                timeout=10, stdin=subprocess.DEVNULL).stdout
        match = re.search(r"(\d+\.\d+)", output)
        return match.group(1) if match else ""
    except (OSError, subprocess.SubprocessError):
        return ""


def memory_mb(available: bool = False) -> int:
    try:
        text = Path("/proc/meminfo").read_text("utf-8")
    except OSError:
        return 0
    wanted = "MemAvailable" if available else "MemTotal"
    match = re.search(rf"^{wanted}:\s+(\d+)\s+kB", text, re.M)
    return int(int(match.group(1)) / 1024) if match else 0


def disk_free_gb(path: Path) -> float:
    try:
        return shutil.disk_usage(str(path)).free / (1 << 30)
    except OSError:
        return 0.0


def cpu_count() -> int:
    return os.cpu_count() or 1


def fedora_version(release: dict | None = None) -> int | None:
    """The Fedora major version, or None on another distribution."""
    release = read_os_release() if release is None else release
    if release.get("ID", "").lower() not in ("fedora", "rhel", "centos", "rocky", "almalinux"):
        return None
    try:
        return int(str(release.get("VERSION_ID", "")).split(".")[0])
    except ValueError:
        return None


def elf_report(path: Path) -> dict:
    """Architecture, interpreter, required library sonames and symbol versions of an ELF file."""
    info = {"path": str(path), "exists": Path(path).is_file()}
    if not info["exists"]:
        return info
    info["size"] = Path(path).stat().st_size
    header = Path(path).read_bytes()[:20]
    if header[:4] != b"\x7fELF":
        info["elf"] = False
        return info
    info["elf"] = True
    info["bits"] = 64 if header[4] == 2 else 32 if header[4] == 1 else 0
    info["endian"] = "little" if header[5] == 1 else "big"
    info["machine"] = {0x3E: "x86-64", 0xB7: "aarch64", 0x03: "i386"}.get(int.from_bytes(header[18:20], "little"), "unknown")
    dynamic = run(["objdump", "-p", str(path)])
    text = dynamic.stdout if dynamic.returncode == 0 else ""
    info["needed"] = sorted(set(re.findall(r"NEEDED\s+(\S+)", text)))
    info["interpreter"] = (re.search(r"Requesting program interpreter:\s*(\S+?)\]", text) or [None, ""])[1] if text else ""
    info["symbol_versions"] = sorted(set(re.findall(r"\b(GLIBC(?:XX)?_\d+\.\d+(?:\.\d+)?)\b", text)))
    return info


def ldd(path: Path) -> dict:
    """`ldd` of a binary: resolved libraries and the ones the machine cannot find."""
    result = run(["ldd", str(path)])
    missing, resolved = [], []
    for line in (result.stdout or "").splitlines():
        line = line.strip()
        if "=> not found" in line:
            missing.append(line.split("=>")[0].strip())
        elif "=>" in line:
            name, _, rest = line.partition("=>")
            resolved.append({"name": name.strip(), "path": rest.strip().split(" (")[0]})
        elif line.startswith("/") and "(" in line:
            resolved.append({"name": line.split(" (")[0], "path": line.split(" (")[0]})
    return {"ok": result.returncode == 0 and not missing, "missing": missing, "libraries": resolved,
            "stderr": (result.stderr or "").strip()}


def banner(text: str) -> str:
    return f"\n== {text} " + "=" * max(0, 68 - len(text))


def eprint(*parts) -> None:
    print(*parts, file=sys.stderr, flush=True)
