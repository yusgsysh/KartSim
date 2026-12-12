#!/usr/bin/env python3
"""Run kart-train's test groups, minus the ones that need the game containers.

`kart-train/webclone/run_tests.py` runs nine groups. A few of them need the
prepared checkout that setup_env.py produces (the 3.5 GiB p3553 containers and
the kart-profiles.json derived from them). Those cannot pass on a public
checkout, so they are skipped here with the reason from needs-resources.txt —
never reported as passing.

Everything else runs exactly the way run_tests.py runs it: the same groups, the
same commands, the same interpreter.

    python3 offline/ci/trainer-tests.py --out results/training-tests.json
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import sys
import time
from pathlib import Path

DEFAULT_DENY = Path(__file__).with_name("needs-resources.txt")


def load_run_tests(webclone: Path):
    path = webclone / "run_tests.py"
    spec = importlib.util.spec_from_file_location("kart_run_tests", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def read_deny(path: Path) -> dict:
    """Kept for callers that want just the keys."""
    return parse_deny(path)


def parse_deny(path: Path) -> dict:
    """key -> reason, keeping the comment text after '#'."""
    denied = {}
    for line in path.read_text("utf-8").splitlines() if path.is_file() else []:
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        body, _, comment = line.partition("#")
        body = body.strip()
        if ":" not in body:
            continue
        denied[body] = comment.strip()
    return denied


def filtered(groups: list, denied: dict) -> tuple[list, list]:
    """Drop denied modules/scripts; keep every group that still has commands."""
    kept, skipped = [], []
    for group in groups:
        name = group["name"]
        if f"group:{name}" in denied:
            skipped.append({"group": name, "target": "（整组）", "reason": denied[f"group:{name}"]})
            continue
        commands = []
        for command in group["commands"]:
            if command[:2] == ["-m", "unittest"]:
                modules = command[2:]
                kept_modules = []
                for module in modules:
                    key = f"{name}:{module}"
                    if key in denied:
                        skipped.append({"group": name, "target": module, "reason": denied[key]})
                    else:
                        kept_modules.append(module)
                if kept_modules:
                    commands.append(["-m", "unittest", *kept_modules])
                continue
            key = f"{name}:{command[1]}" if command and command[0] == "node" and len(command) > 1 else None
            if key and key in denied:
                skipped.append({"group": name, "target": command[1], "reason": denied[key]})
                continue
            commands.append(command)
        if commands:
            kept.append({**group, "commands": commands})
        elif not any(key.startswith(f"group:{name}:") for key in denied):
            skipped.append({"group": name, "target": "（整组）", "reason": "全部命令都被跳过"})
    return kept, skipped


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--webclone", default="kart-train/webclone")
    parser.add_argument("--deny", default=str(DEFAULT_DENY))
    parser.add_argument("--out", default="results/training-tests.json")
    args = parser.parse_args(argv)

    run_tests = load_run_tests(Path(args.webclone).resolve())
    denied = parse_deny(Path(args.deny))
    groups, skipped = filtered(run_tests.TEST_GROUPS, denied)
    node = run_tests.node_path()

    print(f"运行 {len(groups)} 组；跳过 {len(skipped)} 项（需要 p3553 游戏资源或已准备好的检出）")
    for entry in skipped:
        print(f"  跳过 {entry['group']}:{entry['target']}：{entry['reason']}")

    summary, failures = [], 0
    for group in groups:
        passed, elapsed = run_tests.run_group(group, node)
        summary.append(f"{group['name']}:{'pass' if passed else 'fail'}")
        if not passed:
            failures += 1

    payload = {
        "status": "ok" if failures == 0 else "failed",
        "groups": " ".join(summary),
        "failed_groups": failures,
        "skipped": skipped,
        "note": "跳过的是需要 p3553 容器的测试，原因见 offline/ci/needs-resources.txt",
        "finished": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(payload, indent=1, ensure_ascii=False) + "\n", "utf-8")
    print(json.dumps(payload, indent=1, ensure_ascii=False))
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
