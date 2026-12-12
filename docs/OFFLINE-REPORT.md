# 离线能力报告

> **这份文件在发布流水线里会被覆盖。** `v*` 标签触发的
> `.github/workflows/release-offline.yml` 用各 Job 的真实结果
> （`native.json`、`python-wheels.json`、`node-runtime.json`、`offline-test.json`、
> `benchmark.json` …）重新生成它，生成逻辑在
> `offline/kartsim_offline/report.py`，每个格子对应一个确实运行过的步骤。
>
> 下面这一份是**仓库内的当前状态**：流水线尚未运行过，所以除了本机能验证的
> 项目，其余都是「未验证」。不要把这份当成已经验收的离线包。

## 1. 离线能力总表（仓库内状态）

| 组件 | 是否已打包 | 是否离线安装 | 是否离线运行 | 说明 |
|---|---|---|---|---|
| Python Runtime | 未验证 | 未验证 | 未验证 | 发布包内为 python-build-standalone 3.11，由 `python-wheels` Job 下载 |
| Python Wheels | 未验证 | 未验证 | 未验证 | cp311；numpy + torch 及其传递依赖 |
| PyTorch | 未验证 | 未验证 | 未验证 | CPU 与 cu128 两套 wheelhouse，分开打包 |
| CUDA Runtime | 未验证 | 未验证 | 未验证 | 在 torch 的 `nvidia-*` wheel 里，不含 CUDA Toolkit |
| NVIDIA Driver | 用户提供 | 否 | 是 | 本机实测 RTX 2060 / 驱动 620.85.02 / CC 7.5 |
| Node.js | 未验证 | 未验证 | 未验证 | 官方 linux-x64 22.x；不使用 Bun |
| C++ Native | **是**（本机编译） | 未验证 | **是**（本机编译并运行） | `kart-native-env` 325 KiB，见 §3 |
| 系统动态库 | 否（Fedora 自带） | 不适用 | **是**（本机 ldd 通过） | 只依赖 glibc / libstdc++ / libgcc / libm |
| 游戏资源 | 否 | 不适用 | 未验证 | 版权原因不进包，玩家导入后由脚本校验 1930 个 sha256 |
| PPO | **是**（源码） | 未验证 | 未验证 | 上游自研 PPO；没有 Gymnasium |
| TensorBoard | 不适用 | 不适用 | 不适用 | 上游没有 TensorBoard 集成，日志是 progress.csv / log.txt |

## 2. 本机已经验证的事实

环境：Fedora 45 x86_64 · g++ 16.2.1 · glibc 2.44 · Node 24.22.3 · 无 numpy/torch

| 项目 | 命令 | 结果 |
|---|---|---|
| C++ 引擎编译 | `CXX=g++ sh kart-native/build.sh` | 成功，`build/kart-native-env` 325,352 字节 |
| ELF 架构 | `objdump -p` | x86-64，动态链接，最高 `GLIBC_2.38` / `GLIBCXX_3.4.29` |
| 动态库 | `ldd` | libstdc++、libm、libgcc_s、libc，全部由系统提供，无缺失 |
| 数学一致性 | `node tests/mathcheck.mjs 400000 \| ./build/mathcheck` | 13 个函数各约 40 万组输入，**0 处不同** |
| 参数表 | `python -m kartsim_offline config --print` | ppo.yaml 逐项翻译成 train.py 的 33 个参数 |
| 启动器测试 | `python3 webclone/run_tests.py --only webclone` | 35 个测试中 34 个通过；唯一失败项需要 numpy（本机没装），CI 会安装 |
| NVIDIA | `nvidia-smi --query-gpu=name,driver_version,compute_cap` | RTX 2060 · 620.85.02 · 7.5（满足 cu128 的 ≥570.26 / ≥7.5） |

## 3. 还没有验证的（流水线会补）

| 项目 | 为什么现在没有 | 由哪个 Job 补 |
|---|---|---|
| 离线装 Python 环境 | 需要先下载 cp311 wheel（数百 MB 到数 GB），按任务要求不在本机下载 | `python-wheels`、`offline-test` |
| 离线装 npm 依赖 | 同上 | `node-runtime`、`offline-test` |
| 训练 / 续训 / 评测 | 需要 torch 与 3.5 GiB 游戏资源 | `offline-test` |
| C++ 与 JS 逐拍一致（x86_64） | 需要游戏资源与 Node 打包 | `offline-test`（`run-parity.py`） |
| CUDA 真机训练 | CI runner 没有 GPU | 只能由目标机器自测；报告会写「构建机没有 NVIDIA 显卡」 |
| Benchmark 数字 | 需要真实训练 | `offline-test`（`benchmark.sh`） |

## 4. 已明确的缺口（不会随着流水线消失）

- **游戏资源不在包内**：版权属于原权利人。`scripts/import-resources.sh` 负责导入与
  校验；没有资源时训练会停下并说明原因。
- **NVIDIA 驱动不在包内**：由用户机器提供，安装器不会升级它。
- **TensorBoard 不支持**：上游没有这个集成，本包不打包未使用的依赖。
- **多机训练不在离线包里**：上游的 farm/worker 链路可以本机跑，但跨机器需要网络；
  本包只覆盖单机。
- **面板 UI 不在离线训练路径**：训练是纯命令行；浏览器面板属于上游的本地功能。
