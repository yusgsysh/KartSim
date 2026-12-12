"""One entry point for everything the shell scripts need.

    python -m kartsim_offline doctor   [--root DIR] [--json] [--full]
    python -m kartsim_offline verify   [--root DIR] [--extra] [--quiet]
    python -m kartsim_offline config   [--config FILE] [--print] [--extra "..."]
    python -m kartsim_offline warm     [--root DIR] [--skip-profiles]
    python -m kartsim_offline evaluate-plan --checkpoint FILE
    python -m kartsim_offline report   --results DIR --out FILE
    python -m kartsim_offline build    --dest DIR --version V --commit SHA [...]

Exit codes: 0 everything checked is fine, 1 something blocks, 2 usage error.
"""
from __future__ import annotations

import argparse
import json
import os
import sys

from . import build as builder
from . import doctor, launch, report, util, verify, warm, yamlconf
from .paths import layout as make_layout


def cmd_doctor(args) -> int:
    report_ = doctor.run(make_layout(args.root), full=args.full)
    gate = args.gate
    if args.json:
        print(json.dumps(report_.as_json(), indent=1, ensure_ascii=False))
    else:
        scope_name = {"install": "安装", "cuda": "CUDA", "train": "训练"}
        for check in report_.checks:
            status = check.status
            suffix = ""
            if status == doctor.BLOCK and gate not in ("", "any") and check.blocks != gate:
                # Not this phase's problem: say so instead of stopping the reader.
                status = doctor.WARN
                suffix = f"（只影响{scope_name.get(check.blocks, '后续')}）"
            mark = {"ok": "好", "warn": "警告", "block": "错误"}[status]
            print(f"  [{mark}] {check.name}：{check.detail}{suffix}", flush=True)
        print()
        blocking = doctor.gate_failures(report_, gate)
        if blocking:
            print(f"有 {len(blocking)} 项会阻止{scope_name.get(gate, '使用')}：")
            for check in blocking:
                print(f"  - {check.name}：{check.detail}")
        else:
            print("没有阻止使用的问题。")
    return 1 if doctor.gate_failures(report_, gate) else 0


def cmd_verify(args) -> int:
    result = verify.run(make_layout(args.root), extra=args.extra, quiet=args.quiet)
    for warning in result.warnings[:20]:
        print(f"  [警告] {warning}")
    if result.failures:
        print(f"\n有 {len(result.failures)} 处不一致：")
        for failure in result.failures[:40]:
            print(f"  - {failure}")
        print("\n这个包不完整或被改过，请不要安装。")
    else:
        print(f"\n包完整：{result.checked} 个文件、wheel 与清单全部一致。")
    return result.exit_code()


def cmd_config(args) -> int:
    root = make_layout(args.root)
    path = args.config or (root.configs / "ppo.yaml")
    options = launch.trainer_options(root.trainer)
    cfg = yamlconf.load(path)
    plan = launch.build(cfg, options, extra=args.extra or [])
    for note in plan.notes:
        print(f"[info] {note}", file=sys.stderr)
    for warning in plan.warnings:
        print(f"[警告] {warning}", file=sys.stderr)
    if args.argv_nul:
        sys.stdout.write("\0".join(plan.argv) + "\0")
    elif args.print or args.dry_run:
        print(" ".join(_quote(part) for part in plan.argv))
    return 0


def _quote(text: str) -> str:
    return text if all(char.isalnum() or char in "-_./=" for char in text) else "'" + text.replace("'", "'\\''") + "'"


def cmd_warm(args) -> int:
    return warm.run(make_layout(args.root), skip_profiles=args.skip_profiles)


def cmd_evaluate_plan(args) -> int:
    values = launch.checkpoint_args(args.checkpoint)
    if not values.get("map"):
        print("[警告] 从 checkpoint 里读不到地图编号，请用 --map 指定。", file=sys.stderr)
        return 1
    print(json.dumps(values, ensure_ascii=False))
    return 0


def cmd_report(args) -> int:
    out = report.write(args.results, args.out)
    print(f"[做] 已生成 {out}")
    return 0


def cmd_build(args) -> int:
    from pathlib import Path

    def path(value):
        return Path(value).expanduser().resolve() if value else None

    build = builder.Build(
        version=args.version,
        commit=args.commit,
        dest=path(args.dest),
        wheels=path(args.wheels_dir),
        wheels_cuda=path(args.cuda_wheels_dir),
        node=path(args.node_dir),
        node_modules_cache=path(args.npm_cache),
        python=path(args.python_dir),
        uv=path(args.uv),
        native=path(args.native),
        lock=args.lock,
        cuda_lock=args.cuda_lock,
        fedora=args.fedora,
        zip=not args.stage_only,
        cuda_external=args.cuda_external,
    )
    return builder.run(build)


def cmd_machine(args) -> int:
    print(json.dumps(util.machine(), indent=1, ensure_ascii=False))
    return 0


def cmd_resources(args) -> int:
    from . import resources
    return resources.run(make_layout(args.root), args.mirror, args.full, args.copy, args.check)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="kartsim_offline", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)

    def root_flag(target):
        target.add_argument("--root", default=None, help="包根目录（默认自动识别）")

    p = sub.add_parser("doctor", help="检查本机与这个包能否安装、训练")
    root_flag(p)
    p.add_argument("--json", action="store_true")
    p.add_argument("--full", action="store_true", help="校验全部资源容器（慢）")
    p.add_argument("--gate", choices=("any", "install", "cuda", "train"), default="any",
                   help="退出码只看这一阶段的问题（默认 any）")
    p.set_defaults(func=cmd_doctor)

    p = sub.add_parser("verify", help="按 SHA256SUMS 校验包完整性")
    root_flag(p)
    p.add_argument("--extra", action="store_true", help="另外检查清单外的文件")
    p.add_argument("--quiet", action="store_true")
    p.set_defaults(func=cmd_verify)

    p = sub.add_parser("config", help="把 ppo.yaml 翻译成训练程序的命令行")
    root_flag(p)
    p.add_argument("--config", default=None)
    p.add_argument("--print", dest="print", action="store_true")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--argv-nul", action="store_true", help="按 NUL 分隔输出参数，供 bash 读入数组")
    p.add_argument("--extra", action="append", help="附加给训练程序的参数（可重复）")
    p.set_defaults(func=cmd_config)

    p = sub.add_parser("warm", help="构建 JS 模拟服务器（需要已装好的 .venv）")
    root_flag(p)
    p.add_argument("--skip-profiles", action="store_true")
    p.set_defaults(func=cmd_warm)

    p = sub.add_parser("evaluate-plan", help="从 checkpoint 读出地图，供 evaluate.sh 使用")
    p.add_argument("--checkpoint", required=True)
    p.set_defaults(func=cmd_evaluate_plan)

    p = sub.add_parser("report", help="由 Job 结果生成 OFFLINE-REPORT.md")
    p.add_argument("--results", required=True)
    p.add_argument("--out", required=True)
    p.set_defaults(func=cmd_report)

    p = sub.add_parser("build", help="组装发布用的目录与 ZIP")
    p.add_argument("--dest", required=True)
    p.add_argument("--version", required=True)
    p.add_argument("--commit", default="")
    p.add_argument("--wheels-dir", default=None)
    p.add_argument("--cuda-wheels-dir", default=None)
    p.add_argument("--node-dir", default=None)
    p.add_argument("--npm-cache", default=None)
    p.add_argument("--python-dir", default=None)
    p.add_argument("--uv", default=None)
    p.add_argument("--native", default=None)
    p.add_argument("--lock", default=None, help="requirements.lock generated by the wheel job")
    p.add_argument("--cuda-lock", default=None, help="requirements-cuda.lock for the cu128 wheelhouse")
    p.add_argument("--fedora", default="42")
    p.add_argument("--cuda-external", action="store_true",
                   help="记下 CUDA wheel 但不放进包（它们作为单独的分卷资产发布）")
    p.add_argument("--stage-only", action="store_true", help="只组装目录，不生成 ZIP（CI 先加报告再打包）")
    p.set_defaults(func=cmd_build)

    p = sub.add_parser("machine", help="打印本机信息（JSON）")
    p.set_defaults(func=cmd_machine)

    p = sub.add_parser("resources", help="校验并链接玩家自备的游戏资源容器")
    root_flag(p)
    p.add_argument("--mirror", default=None, help="KartSim 的 mirror/ 或 p3553/ 目录")
    p.add_argument("--full", action="store_true", help="校验全部容器（默认抽查 24 个）")
    p.add_argument("--copy", action="store_true", help="复制容器而不是做符号链接")
    p.add_argument("--check", action="store_true", help="只检查，不改动")
    p.set_defaults(func=cmd_resources)

    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except util.Problem as error:
        sys.stdout.flush()
        print(f"\n[错误] {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
