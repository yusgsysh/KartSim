#!/usr/bin/env python3
"""Run the client's physics/driving/vehicle/world test files that a public checkout can run.

kart-train and the client share this physics engine, so its tests are the closest
thing to a physics gate. Two kinds of file cannot run outside the maintainers'
copy, and upstream says so in README.md ("What is not open source"):

  * files that read `recovered/` — the reconstructed original-release code that is
    deliberately not published;
  * files that read the p3553 game containers or extract a track from them.

Running those here would report a red build that has nothing to do with this
package. Instead each file is classified by what it reads, the runnable ones are
executed, and the skipped ones are listed with the reason in the JSON so the
report never pretends they passed.

    python3 offline/ci/client-tests.py --client client --out results/physics-tests.json
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import re
import subprocess
import sys
from pathlib import Path

# What makes a test file dependent on material a public checkout does not have.
NEEDS_UNPUBLISHED = (
    (re.compile(r"recovered/"), "需要未公开的 recovered/（原版反编译代码）"),
    (re.compile(r"mirror/p3553|\.rho5|\.rho\b|rho-extract|archive-index"), "需要 p3553 游戏资源容器"),
    (re.compile(r"webclone/site|KART_RESOURCE_ROOT"), "需要 webclone/site 资源镜像"),
)

# The same globs package.json's `npm test` uses for these areas.
GLOBS = (
    "tests/*.test.mjs",
    "src/physics/*.test.ts",
    "src/driving/*.test.ts",
    "src/vehicle/*.test.ts",
    "src/world/*.test.ts",
    "src/world/*.test.mjs",
)


def classify(path: Path) -> str | None:
    text = path.read_text("utf-8", errors="replace")
    for pattern, reason in NEEDS_UNPUBLISHED:
        if pattern.search(text):
            return reason
    return None


def discover(client: Path) -> tuple[list, list]:
    runnable, skipped = [], []
    for pattern in GLOBS:
        for name in sorted(glob.glob(str(client / pattern))):
            path = Path(name)
            reason = classify(path)
            if reason:
                skipped.append({"file": str(path.relative_to(client)), "reason": reason})
            else:
                runnable.append(str(path.relative_to(client)))
    return runnable, skipped


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--client", default="client")
    parser.add_argument("--out", default="results/physics-tests.json")
    parser.add_argument("--typecheck", default="pass", help="这个 Job 的类型检查结果（pass/fail/success…）")
    args = parser.parse_args(argv)

    client = Path(args.client).resolve()
    runnable, skipped = discover(client)
    print(f"可以跑 {len(runnable)} 个测试文件；跳过 {len(skipped)} 个（需要未公开材料）")
    for entry in skipped[:40]:
        print(f"  跳过 {entry['file']}：{entry['reason']}")

    payload = {
        "status": "ok",
        "files_run": len(runnable),
        "files_skipped": len(skipped),
        "skipped": skipped,
        "tests": None,
        "passed": None,
        "failed": None,
        "typecheck": "pass" if args.typecheck in ("pass", "success") else "fail",
        "note": "只运行不依赖 recovered/ 与 p3553 容器的测试文件；其余跳过并注明原因",
    }

    if not runnable:
        payload["status"] = "failed"
        payload["note"] = "没有可运行的测试文件（glob 没有匹配到任何东西）"
        _write(args.out, payload)
        return 1

    command = [os.environ.get("NODE", "node"),
               "--import", "./src/physics/node-raw-test-hook.mjs", "--import", "tsx",
               "--test", *runnable]
    print("$", " ".join(command))
    result = subprocess.run(command, cwd=client, capture_output=True, text=True, encoding="utf-8", errors="replace")
    output = result.stdout + result.stderr
    Path("results").mkdir(exist_ok=True)
    Path("results/physics-tests.log").write_text(output, "utf-8")
    tail = "\n".join(output.strip().splitlines()[-15:])
    print(tail)

    def field(name: str):
        # Node 22 prints TAP-ish "# tests 93"; Node 24 prints "ℹ tests 93".
        match = re.search(rf"[#\u2139]\s*{name} (\d+)", output)
        return int(match.group(1)) if match else None

    payload.update({
        "status": "ok" if result.returncode == 0 else "failed",
        "tests": field("tests"),
        "passed": field("pass"),
        "failed": field("fail"),
    })
    _write(args.out, payload)
    return 0 if result.returncode == 0 else 1


def _write(path: str, payload: dict) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(payload, indent=1, ensure_ascii=False) + "\n", "utf-8")
    print(json.dumps(payload, indent=1, ensure_ascii=False))


if __name__ == "__main__":
    sys.exit(main())
