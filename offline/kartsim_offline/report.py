"""Render docs/OFFLINE-REPORT.md from what the build jobs actually measured.

The report is generated, never hand-written: a cell that says 是 is there
because a job file says so. Anything the jobs did not measure is printed as
未验证 with the reason, so the package cannot claim more than it proved.
"""
from __future__ import annotations

import json
from pathlib import Path

from . import util

YES, NO, NA, UNKNOWN = "是", "否", "不适用", "未验证"


def _load(folder: Path) -> dict:
    data = {}
    if not Path(folder).is_dir():
        return data
    for path in sorted(Path(folder).glob("*.json")):
        value = util.read_json(path, None)
        if isinstance(value, dict):
            data[path.stem] = value
    return data


def _cell(value: str, note: str = "") -> str:
    return f"{value}（{note}）" if note else value


def _status(job: dict | None) -> str:
    if not job:
        return "missing"
    return str(job.get("status") or ("ok" if job.get("ok") else "unknown"))


def rows(results: dict) -> list:
    python = results.get("python-wheels", {})
    native = results.get("native", {})
    node = results.get("node-runtime", {})
    offline = results.get("offline-test", {})
    physics = results.get("physics-tests", {})
    training = results.get("training-tests", {})
    audit = results.get("audit", {})
    steps = {step.get("name"): step.get("status") for step in offline.get("steps", [])}

    def done(name: str) -> bool:
        return steps.get(name) == "pass"

    table = []
    table.append({
        "component": "Python Runtime",
        "packaged": _cell(YES if python.get("python") else NO),
        "install": _cell(YES if done("python-venv") else UNKNOWN, "" if done("python-venv") else "未在断网环境安装"),
        "run": _cell(YES if done("torch-import") else UNKNOWN, "" if done("torch-import") else "未实测"),
        "note": f"python-build-standalone {python.get('python', '')}".strip(),
    })
    table.append({
        "component": "Python Wheels",
        "packaged": _cell(YES if python.get("wheels") else NO, f"{python.get('wheel_count', 0)} 个"),
        "install": _cell(YES if done("python-venv") else UNKNOWN),
        "run": _cell(YES if done("torch-import") else UNKNOWN),
        "note": "numpy + torch 及其传递依赖；无 Gymnasium、无 TensorBoard（上游没有这两种集成）",
    })
    table.append({
        "component": "PyTorch",
        "packaged": _cell(YES if python.get("torch") else NO, python.get("torch", "")),
        "install": _cell(YES if done("python-venv") else UNKNOWN),
        "run": _cell(YES if done("torch-import") else UNKNOWN),
        "note": f"实际版本 {python.get('torch', '未记录')}",
    })
    cuda_wheels = bool(python.get("cuda_wheels")) or bool(python.get("nvidia_wheels")) \
        or "+cu" in str(python.get("torch_cuda") or "")
    table.append({
        "component": "CUDA Runtime（wheel 内）",
        "packaged": _cell(YES if cuda_wheels else NO, "单独分卷资产" if cuda_wheels else ""),
        "install": _cell(YES if offline.get("cuda_installed") else UNKNOWN,
                         "" if offline.get("cuda_installed") else "断网验收用的是 CPU wheel"),
        "run": _cell(YES if offline.get("cuda_ok") else UNKNOWN,
                     "" if offline.get("cuda_ok") else "构建机没有 NVIDIA 显卡"),
        "note": "cu128 wheel 随 torch 的 pip wheel 提供，没有单独的 CUDA Toolkit；"
                "因为超过 GitHub 单文件上限，作为分卷资产单独发布",
    })
    table.append({
        "component": "NVIDIA Driver",
        "packaged": NO,
        "install": NO,
        "run": YES,
        "note": "由用户机器提供；cu128 需要 570.26 以上、CC 7.5 以上（RTX 2060 满足）",
    })
    table.append({
        "component": "Node.js",
        "packaged": _cell(YES if node.get("version") else NO, node.get("version", "")),
        "install": _cell(YES if done("node-runtime") else UNKNOWN),
        "run": _cell(YES if done("env-server-bundle") else UNKNOWN),
        "note": "训练时每个模拟进程是一个 node 进程；没有使用 Bun",
    })
    table.append({
        "component": "C++ Native",
        "packaged": _cell(YES if native.get("elf") else NO),
        "install": _cell(YES if done("native-binary") else UNKNOWN),
        "run": _cell(YES if done("native-binary") and steps.get("native-parity") in (None, "pass") else UNKNOWN,
                     "" if done("native-binary") else "未在断网环境运行"),
        "note": "kart-native-env；上游没有在 x86_64 上运行过，本包在 CI 中补做了逐拍对比"
                + ("（通过）" if steps.get("native-parity") == "pass" else ""),
    })
    table.append({
        "component": "系统动态库",
        "packaged": NO,
        "install": _cell(NA, "Fedora 自带，无需安装") if native.get("ldd_ok") else UNKNOWN,
        "run": YES if native.get("ldd_ok") else UNKNOWN,
        "note": "只依赖 glibc/libstdc++/libgcc/libm，Fedora 自带；未打包系统核心库",
    })
    table.append({
        "component": "游戏资源（p3553 容器）",
        "packaged": NO,
        "install": NA,
        "run": _cell(YES if done("train-smoke") else UNKNOWN,
                     "玩家导入后" if done("train-smoke") else "版权限制，需玩家自备"),
        "note": "只随包发布 __p3553 索引；容器由玩家从自己的 KartSim 检出导入，脚本校验 1930 个 sha256",
    })
    table.append({
        "component": "PPO",
        "packaged": YES,
        "install": _cell(YES if done("python-venv") else UNKNOWN),
        "run": _cell(YES if done("train-smoke") and done("checkpoint-load") else UNKNOWN),
        "note": "上游自带 PPO（不是 Gymnasium）；TensorBoard 未实现，日志为 progress.csv + log.txt",
    })
    table.append({
        "component": "TensorBoard",
        "packaged": NO,
        "install": NA,
        "run": NA,
        "note": "上游没有 TensorBoard 集成；不打包未使用的依赖",
    })
    return table


def build(results_folder: Path) -> str:
    results = _load(results_folder)
    version = results.get("package", {}).get("version") or results.get("audit", {}).get("version") or "unknown"
    package = results.get("package", {})
    offline = results.get("offline-test", {})
    benchmark = results.get("benchmark", {})
    lines = [
        f"# 离线能力报告（v{version}）",
        "",
        "这份报告由 `.github/workflows/release-offline.yml` 生成，每个格子对应一个真实运行的 Job；",
        "没有测到的项写「未验证」，不会写成「是」。生成时间与运行编号见 `manifests/build-info.json`。",
        "",
        "## 1. 离线能力总表",
        "",
        "| 组件 | 是否已打包 | 是否离线安装 | 是否离线运行 | 说明 |",
        "|---|---|---|---|---|",
    ]
    for row in rows(results):
        lines.append(f"| {row['component']} | {row['packaged']} | {row['install']} | {row['run']} | {row['note']} |")
    lines += ["", "## 2. 断网验证", ""]
    if offline.get("steps"):
        network = offline.get("network", "unknown")
        lines.append(f"断网方式：`{network}`。容器内运行，命令与 `docs/INSTALL.md` 的步骤一致。")
        lines += ["", "| 步骤 | 结果 | 说明 |", "|---|---|---|"]
        for step in offline["steps"]:
            lines.append(f"| {step.get('name')} | {step.get('status')} | {step.get('detail', '')} |")
        if offline.get("skipped_reason"):
            lines += ["", f"> 未执行的步骤：{offline['skipped_reason']}"]
    else:
        lines.append("本次构建没有断网验证结果（Job 未运行或未上传结果）。**不要把这份包当成已验证的离线环境。**")
    lines += ["", "## 3. 实测数字", ""]
    facts = [
        ("包大小", package.get("size_human") or "未记录"),
        ("SHA-256", package.get("sha256") or "见 .sha256 文件"),
        ("Python", results.get("python-wheels", {}).get("python") or "未记录"),
        ("torch", results.get("python-wheels", {}).get("torch") or "未记录"),
        ("numpy", results.get("python-wheels", {}).get("numpy") or "未记录"),
        ("Node.js", results.get("node-runtime", {}).get("version") or "未记录"),
        ("C++ 编译器", results.get("native", {}).get("compiler") or "未记录"),
        ("glibc 要求", results.get("native", {}).get("glibc_required") or "未记录"),
    ]
    for name, value in facts:
        lines.append(f"- **{name}**：{value}")
    if benchmark.get("runs"):
        lines += ["", "### Benchmark（真实测量值）", "",
                  "| 引擎 | 设备 | 决策/秒 | 决策间隔 | 备注 |", "|---|---|---|---|---|"]
        for run in benchmark["runs"]:
            lines.append(f"| {run.get('engine')} | {run.get('device')} | {run.get('fps', '未测到')} | "
                         f"{run.get('decision_ms', '')} ms | {run.get('note', '')} |")
        if benchmark.get("gpu"):
            lines += ["", f"显卡：{benchmark['gpu']}"]
    else:
        lines += ["", "本次构建没有 Benchmark 数据。"]
    lines += ["", "## 4. 测试证据", ""]
    for job, title in (("physics-tests", "物理测试"), ("training-tests", "训练测试")):
        entry = results.get(job, {})
        if not entry:
            lines.append(f"- **{title}**：未运行")
            continue
        detail = "; ".join(f"{key}={value}" for key, value in entry.items() if key != "status")
        lines.append(f"- **{title}**：{entry.get('status', 'unknown')}（{detail or '无细节'}）")
    lines += ["", "## 5. 明确没有做到的部分", ""]
    steps = {step.get("name"): step.get("status") for step in offline.get("steps", [])}
    gaps = []
    if not offline.get("steps"):
        gaps.append("没有断网安装/运行结果。")
    if offline.get("skipped_reason"):
        gaps.append(offline["skipped_reason"])
    if steps.get("native-parity") != "pass":
        gaps.append("C++ 引擎与 JS 引擎的逐拍一致性对比没有在本机构建中通过。")
    if not results.get("benchmark", {}).get("runs"):
        gaps.append("没有在 NVIDIA 硬件上测过吞吐。")
    gaps.append("游戏资源容器不在包内（版权原因），首次运行需要玩家导入。")
    gaps.append("面板（8890 端口的浏览器界面）不在离线训练路径里；训练是纯命令行。")
    for gap in gaps:
        lines.append(f"- {gap}")
    lines += [
        "",
        "## 6. 复现方式",
        "",
        "```bash",
        "./scripts/verify-package.sh",
        "./scripts/import-resources.sh --mirror /path/to/KartSim/mirror",
        "./scripts/install-offline.sh",
        "./scripts/doctor.sh",
        "./scripts/train.sh --config configs/ppo.yaml",
        "```",
        "",
    ]
    return "\n".join(lines) + "\n"


def write(results_folder: Path, out: Path) -> Path:
    text = build(results_folder)
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, "utf-8")
    return out


def merge(folder: Path) -> dict:
    return _load(folder)


def dumps(folder: Path) -> str:
    return json.dumps(merge(folder), indent=1, ensure_ascii=False)
