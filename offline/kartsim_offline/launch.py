"""Translate configs/ppo.yaml into the trainer's command line.

The trainer (kart-train/webclone/rl/train.py) is a plain argparse program with
about 70 options. Rather than restating them here — and silently drifting the
day upstream adds one — the option table is read from that file's source, so
the package knows which flags exist, which ones are switches and which ones
take a value.

Nothing here imports torch: this runs with the system Python during install and
with the virtual environment's Python when a training starts.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from . import util

# "auto" is resolved from the machine. The learner keeps one CPU thread busy per
# env process; 64 lanes on a 16 GB machine is the conservative default this
# package ships (docs/TRAINING.md explains how to raise it).
AUTO_LANES_SMALL = 64
AUTO_LANES_LARGE = 96
LARGE_MEMORY_MB = 24 * 1024


@dataclass
class Option:
    flag: str
    kind: str = "value"          # value | switch | optional
    type: str = "str"            # str | int | float
    choices: tuple = ()
    key: str = ""                # config spelling: flag with underscores


@dataclass
class Plan:
    argv: list = field(default_factory=list)
    warnings: list = field(default_factory=list)
    notes: list = field(default_factory=list)


def scan_options(source: str) -> dict:
    """{config key} -> Option for every ap.add_argument("--...") in the trainer.

    Config keys use underscores (`episode_steps`), the flag keeps its hyphens
    (`--episode-steps`); both spellings are checked against each other in build().
    """
    options: dict[str, Option] = {}
    for match in re.finditer(r'add_argument\(\s*"--([a-z0-9-]+)"', source):
        flag = match.group(1)
        start = match.end()
        depth, index = 1, start
        while index < len(source) and depth:
            char = source[index]
            if char == "(":
                depth += 1
            elif char == ")":
                depth -= 1
            index += 1
        body = source[start:index]
        option = Option(flag=flag)
        if 'action="store_true"' in body or "action='store_true'" in body:
            option.kind = "switch"
        elif "BooleanOptionalAction" in body:
            option.kind = "optional"
        type_match = re.search(r"type=(int|float)", body)
        if type_match:
            option.type = type_match.group(1)
        choices = re.search(r"choices=\(([^)]*)\)", body)
        if choices:
            option.choices = tuple(
                part.strip().strip("\"'") for part in choices.group(1).split(",") if part.strip()
            )
        option.key = flag.replace("-", "_")
        options[option.key] = option
    return options


def trainer_options(trainer: Path) -> dict:
    try:
        return scan_options(Path(trainer).read_text("utf-8"))
    except OSError as error:
        raise util.Problem(f"读不到训练程序 {trainer}：{error}") from error


def _format(option: Option, value) -> str:
    if isinstance(value, bool):
        return "1" if value else "0"
    if option.type == "int":
        return str(int(value))
    if option.type == "float":
        return repr(float(value))
    return str(value)


def auto_lanes() -> int:
    return AUTO_LANES_LARGE if util.memory_mb() >= LARGE_MEMORY_MB else AUTO_LANES_SMALL


def resolve_auto(values: dict) -> dict:
    """Fill workers/envs/rollout that were left as 'auto' from this machine."""
    values = dict(values)
    lanes = auto_lanes()
    cpus = util.cpu_count()
    if str(values.get("workers", "")).lower() == "auto":
        values["workers"] = max(2, min(8, cpus * 3 // 4))
    if str(values.get("envs", "")).lower() == "auto":
        workers = int(values.get("workers", 4)) or 4
        values["envs"] = max(4, min(32, lanes // workers))
    if str(values.get("torch_threads", "")).lower() == "auto":
        values["torch_threads"] = max(1, min(8, cpus // 2))
    return values


def build(cfg: dict, options: dict, extra: list | None = None) -> Plan:
    """Config mapping -> argv for train.py. Unknown keys are an error, not a guess."""
    plan = Plan()
    unknown = sorted(set(cfg) - set(options))
    if unknown:
        raise util.Problem(
            "配置里有训练程序不认识的键：" + "、".join(f"{key}" for key in unknown)
            + "\n可用键：" + "、".join(sorted(options))
        )
    values = resolve_auto(cfg)
    for key in cfg:                       # keep the file's order: the argv stays readable
        value = values[key]
        option = options[key]
        flag = "--" + key.replace("_", "-")
        if option.kind == "switch":
            if value:
                plan.argv.append(flag)
            continue
        if option.kind == "optional":
            plan.argv.append(flag if value else "--no-" + key.replace("_", "-"))
            continue
        if value is None:
            continue
        if isinstance(value, bool) and option.type != "str":
            value = int(value)
        if isinstance(value, str) and value.lower() in ("auto", "") and option.type != "str":
            plan.warnings.append(f"{key}: 这个选项不接受 auto，已忽略。")
            continue
        if option.choices and str(value) not in option.choices:
            raise util.Problem(
                f"{key} 只能是 {'、'.join(option.choices)}，配置里是 {value!r}。"
            )
        plan.argv += [flag, _format(option, value)]
    for key in ("workers", "envs"):
        if str(cfg.get(key, "")).lower() == "auto":
            plan.notes.append(f"{key}=auto → {values[key]}")
    if extra:
        plan.argv += list(extra)
    return plan


def environment(layout, base: dict | None = None) -> dict:
    """The environment every trainer process gets: our node, our resources."""
    import os

    env = dict(os.environ if base is None else base)
    node_dir = layout.node / "bin"
    path = env.get("PATH", "")
    if node_dir.is_dir():
        env["PATH"] = f"{node_dir}:{path}" if path else str(node_dir)
    env.setdefault("PYTHONUNBUFFERED", "1")
    env.setdefault("PYTHONDONTWRITEBYTECODE", "1")
    # The trainer reads the mirror through webclone/site; the installer points
    # that at assets/, and this keeps a relocated package working too.
    if layout.assets.is_dir():
        env.setdefault("KART_RESOURCE_ROOT", str(layout.root))
        env.setdefault("KART_ASSETS", str(layout.assets))
    return env


def validate_runtime(layout) -> None:
    """Everything a training needs that is not the config file's business."""
    problems = []
    if not layout.trainer.is_file():
        problems.append(f"缺少训练程序：{layout.trainer}")
    if not layout.venv_python.is_file():
        problems.append("训练用的 Python 环境还没有建好，请先运行 scripts/install-offline.sh")
    if not layout.native_binary.is_file() and not layout.node_bin.is_file():
        problems.append("既没有 bin/kart-native-env 也没有离线 Node 运行时，无法运行模拟")
    if not (layout.site.exists()):
        problems.append("没有 webclone/site：请先运行 scripts/import-resources.sh 导入游戏资源")
    if problems:
        raise util.Problem("\n".join(problems))


def checkpoint_map(path: Path) -> str | None:
    """The map recorded in a checkpoint, so `evaluate.sh` needs no --map."""
    return checkpoint_args(path).get("map") or None


# The options a timed race must repeat to be comparable with the training run.
RACE_FIELDS = ("map", "kart", "kart_build", "mode", "speed_version", "speed_tier",
               "repeat", "laps", "finish_aware", "finish_drift_guard", "steer_choices")


def checkpoint_args(path: Path) -> dict:
    """The trainer arguments recorded inside a checkpoint, or {} if it cannot be read."""
    try:
        import torch
    except ImportError:
        return {}
    try:
        data = torch.load(str(path), map_location="cpu", weights_only=False)
    except Exception:                                    # a corrupt or foreign file is a normal answer here
        return {}
    args = data.get("args") if isinstance(data, dict) else None
    if not isinstance(args, dict):
        return {}
    return {key: args[key] for key in RACE_FIELDS if key in args and args[key] is not None}

