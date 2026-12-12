# KartSim 离线训练环境 · 上游审查与离线可行性分析

> 阶段一（Phase 1）交付物。所有结论都标明依据：源码位置、锁文件、构建配置，或
> 在本机（Fedora 45 x86_64，RTX 2060）实际执行的结果。没有依据的推测会被明确标成
> 「未验证」，不写成事实。
>
> 审查对象：本仓库 `main` 分支（`6c631c8`），`kart-train/`、`kart-native/`、
> `client/`、`mirror/`、`.github/workflows/`。
>
> 审查日期：2026-12-12。

---

## 0. 结论摘要

| 问题 | 结论 | 依据 |
|---|---|---|
| 训练需要浏览器 / 前端 UI 吗 | **不需要**。训练是纯命令行 + 每进程一个 Node 进程 | `kart-train/webclone/rl/train.py` 只 `subprocess.Popen(["node","env-server.mjs",...])` |
| 能否完全无渲染运行 | **能**。模拟器是 `bench/env-server.ts` 打包出的 `env-server.mjs`，不创建画布、不读 GPU 图形接口 | 构建入口 `train.py:prepare()`；服务器参数里没有任何渲染项 |
| 训练会联网吗 | **不会**。训练链路没有 HTTP | `train.py` 的联网导入只有 `remote-*`（本机 TCP 桥） |
| Python 依赖 | `numpy`、`torch`，仅此两项直接依赖 | `kart-train/webclone/requirements.txt` |
| 有没有 Gymnasium / TensorBoard | **都没有**，也不该假装有 | 训练器自己实现 PPO；日志是 `progress.csv` + `log.txt` |
| JS 运行时 | **Node.js ≥ 22 + npm**，不用 Bun | `requirements.txt` 注释、`setup_env.py:tools()`、`client/package.json` |
| C++ 引擎构建 | 仓库自带 `kart-native/build.sh`（C++17，clang++/g++） | 已在本机用 g++ 16 编译通过 |
| 训练必需的系统库 | glibc、libstdc++、libgcc、libm（Fedora 自带） | `ldd build/kart-native-env` 实测 |
| 游戏资源能否随包发布 | **不能**，版权属于原权利人 | 仓库 README「What is not open source」；`kart-train/README.md` 版权节 |
| 因此能否「完全离线安装」 | **能**（不含资源） | 见 `docs/OFFLINE-REPORT.md` 的实测表 |
| 因此能否「完全离线运行」 | **能，但前提是资源已由玩家导入** | 同上 |

一句话：**代码、引擎、Python/Node 依赖可以完全离线；游戏资源不行，这是版权问题
不是技术问题。** 本包按这个边界设计，并在报告里如实标注。

---

## 1. 训练链路是怎么跑起来的

### 1.1 入口

`kart-train/webclone/rl/train.py` 是唯一入口（约 1,470 行）。它做的事：

1. `prepare(map_id)`：把 `webclone/bench/*.ts` 与 `webclone/race/race-format.mjs`
   复制进 `webclone/KartSim-src/client/`，再用 `bench/esbuild-bench.mjs`（esbuild）
   把 `env-server.ts` 等 6 个入口打成 `.mjs`；
2. 用 `node rho-extract.mjs <map> track.1s <out>` 从资源容器里抽出该图的赛道数据，
   用 `node track-info.mjs` 读出圈数/名称；
3. `ensure_kart_profiles()`：跑 `kart-profiles.mjs`，从游戏资源里导出所有车型的真实
   物理参数，写 `client/kart-profiles.json`；
4. 起 `--workers` 个 `node env-server.mjs <argv...>` 子进程（或 `kart-native-env`），
   每个进程里模拟 `--envs` 辆车；
5. 主进程用 torch 做 PPO 更新，把 `config.json`、`progress.csv`、`log.txt`、
   `best.pt` / `last.pt` / `farthest.pt` 写进 `runs/<name>/`。

### 1.2 构建副本与 6 个补丁（打包时最容易漏的一步）

训练不直接用 `client/`，而是用 `webclone/KartSim-src/client`：`client/` 的**构建副本**。

- 副本由 `webclone/upstream_src.py:sync()` 生成（逐文件指纹，只写变化的文件）；
- 生成后必须把 `webclone/upstream/*.patch`（6 个）打上去：`start-obstacle-phase`、
  `static-track-layers`、`obstacle-radius`、`ready-speed-icon`、
  `render-record-fallback`、`kartsim-b506105`；
- `webclone/bench/kartenv.ts` 会 `import { START_OBSTACLE_PHASE_MS } from
  "./src/timeattack/lifecycle"` —— 这个导出是补丁加进去的。**不打补丁，esbuild 直接报
  `No matching export`，`env-server.mjs` 打不出来，训练一步都跑不了。**
- 另外三个文件必须放在副本根目录（`setup_env.py:PLACED`）：`esbuild-bench.mjs`、
  `practiceV1-param.xml`（模拟器启动参数，argv[1]）、`result_r01.ksv`（只有导出幽灵用）。

本包的 `offline/kartsim_offline/warm.py` 复刻了这三件事（同步、打补丁、放文件），
并在 `install-offline.sh` 里执行。补丁打不上时直接报错，不静默继续。

### 1.3 两套引擎

| | JS 引擎 | C++ 引擎 |
|---|---|---|
| 可执行 | `node env-server.mjs` | `kart-native-env` |
| 源码 | `client/src/**` + `webclone/bench/**` | `kart-native/src/**` |
| 资源读取 | 运行时读 `webclone/site` | 不读资源；先由 JS 端导出场景文件（`.kns`） |
| 上游验证情况 | macOS 上大量验证 | **只确认 x86_64 能编译**（README 原文：「x86-64 和 Windows 上没有运行过」） |
| 默认 | 是 | 否（面板里可选） |

C++ 引擎有一个额外保护：`kart-native/ported-sources.json` 记录 64 个 JS 源文件的
指纹，JS 改了而 C++ 没跟，训练自动退回 JS 并在日志写明原因
（`rl/native_engine.py:changed_sources`）。

> 这条对打包很关键：**C++ 引擎在目标平台（x86_64）上游没有运行记录**。所以
> `configs/ppo.yaml` 默认 `engine: js`，`kart-native-env` 随包发布但在 CI 里补做
> 一致性对比后才建议启用。本机已经验证 `tests/mathcheck`：13 个数学函数各 40 万组
> 输入，**0 处不同**。

---

## 2. Python 依赖

### 2.1 声明

`kart-train/webclone/requirements.txt`（唯一依赖清单）：

```text
numpy>=1.26
torch>=2.2
# 另外需要 Node.js 22+ 和 git，见 setup_env.py
```

没有 `pyproject.toml`、没有 `uv.lock`、没有 `requirements.lock`。版本是下限约束，
**不满足「固定版本」要求**，所以本包在构建时把它们编译成精确的锁文件
（`manifests/requirements.lock`，由 CI 生成并写入包内），wheel 全集放在
`offline/python-wheels/`。

### 2.2 实际导入

`train.py` 运行时导入（`grep ^import\\|^from`）：

```
numpy, torch, torch.nn, argparse, copy, csv, ctypes, hashlib, json, os, platform,
shlex, shutil, socket, struct, subprocess, sys, threading, time, pathlib
+ kart_build, race_options, native_engine, virtual_walls, action_space
```

训练路径里**没有** gym / gymnasium / tensorboard / wandb / pandas / scipy / opencv。
上游的日志是 CSV（`decisions`、`fps`、`entropy`、`kl`、`value_loss`、`race_s`…），
可视化靠面板页面画 `progress.csv`。

这也是本包不打包 Gymnasium 和 TensorBoard 的原因：**它们不是这个项目的依赖**。
任务书里「包含 Gymnasium / TensorBoard」是通用 RL 项目的默认假设，对这个仓库不成立。
按「禁止根据 README 推测未实现的功能」和「不能把未验证依赖描述成已经完整打包」，
这里选择如实记录，而不是塞两个用不上的包进 ZIP。

### 2.3 Python 版本

- 上游开发环境：Python 3.11（`requirements.txt` 注释）。
- 运行下限：3.10（`setup_env.py:tools()` 检查）。
- 本包：随包提供 **CPython 3.11（python-build-standalone）**，wheel 为 `cp311`。

选择自带解释器而不是用系统 Python 的原因：Fedora 各版本自带的 Python 主版本不同
（40/41 → 3.12，42 → 3.13，43+ → 3.14+），而 torch 的 manylinux wheel 是按 ABI 编译
的。绑死一个 ABI 才能保证「同一个 ZIP 在 Fedora 42–45 上都能装」。

---

## 3. JavaScript / Node.js 依赖

### 3.1 运行时

训练不启动浏览器，但**每个模拟进程都是一个 Node 进程**，所以 Node 是硬依赖。

- 版本：22 以上（`setup_env.py:tools()` 检查 `node --version` 主版本 < 22 报错）。
- 本包：随包提供官方 Node.js 22 linux-x64，装到 `offline/node/`，脚本把它放到
  `PATH` 最前面，所以不受系统 Node 版本影响。
- **Bun 不使用**，因此不打包。任务书允许「根据实际 Runtime 选择」。

### 3.2 npm 依赖

`client/package.json` + `client/package-lock.json`（lockfileVersion 3，120 个包）：

| 类别 | 包 |
|---|---|
| 运行依赖 | `three@0.178.0`、`pako@2.1.0`、`fflate@^0.8.3` |
| 开发依赖 | `typescript@7.0.2`、`vite@8.3.2`、`tsx@4.23.15`、`@babel/parser`、`@babel/traverse`、`@types/*` |
| 训练实际用到的 | **esbuild 0.28.2**（随 vite 安装，`bench/esbuild-bench.mjs` 直接 `import { build } from "esbuild"`） |

训练只需要「能打包 `.ts`」这一项能力，但 `npm ci` 会按锁文件装全部 120 个包。
这不是浪费：`client/src/**` 里 `?raw`、`.csv`、`.xml` 的导入规则和 vite 的解析
行为有关，用同一份 `node_modules` 才能保证和网页版一致。

本包的做法：CI 里跑一次 `npm ci`，把 npm 的 content-addressable 缓存打包成
`offline/node-packages/npm-cache.tar`；目标机器上 `npm ci --offline --cache <该目录>`，
**不访问 registry**，完整性由 `package-lock.json` 里的 integrity 校验。

### 3.3 不打包的前端部分

- `track-img/`（766 张）、`kart-img/`（1544 张）：面板与 3D 预览器用的赛道缩略图和
  车辆卡片，**从游戏资源渲染出来的派生美术**。训练完全不读，且涉及版权，排除。
- `client/dist`：网页构建产物，训练不用，排除。

---

## 4. C++ Native

### 4.1 构建

`kart-native/build.sh`（原样使用，未修改）：

```sh
CXX=${CXX:-clang++ 或 g++}
FLAGS="-std=c++17 -O2 -flto -ffp-contract=off -fno-fast-math -Wall -Wextra"
$CXX $FLAGS -o build/kart-native-env src/*.cpp        # 10 个 .cpp
```

`-ffp-contract=off` 和 `-fno-fast-math` 是**引擎正确性的一部分**（要逐位复现 JS 的
运算顺序），不能因为「优化」删掉。

### 4.2 本机实测（Fedora 45 x86_64，g++ 16.2.1）

```
$ CXX=g++ sh build.sh
built build/kart-native-env with g++
$ ls -l build/kart-native-env
-rwxr-xr-x  325,352 字节
$ objdump -T | grep GLIBC      → GLIBC_2.38（最高）
$ objdump -T | grep GLIBCXX    → GLIBCXX_3.4.29（最高）
$ ldd
    libstdc++.so.6 → /lib64/libstdc++.so.6
    libm.so.6      → /lib64/libm.so.6
    libgcc_s.so.1  → /lib64/libgcc_s.so.1
    libc.so.6      → /lib64/libc.so.6
    /lib64/ld-linux-x86-64.so.2
```

结论：

- **只依赖 4 个系统库**，全部由 `glibc`、`libstdc++`、`libgcc` 提供，任何 Fedora
  都有 → `offline/system-rpms/` 为空是正确结果，不需要下载 RPM 闭包。
- **不复制系统核心库**：把 glibc/libstdc++ 塞进 `bin/runtime-libraries/` 再用
  `LD_LIBRARY_PATH` 覆盖，会和系统其它程序冲突，也会绕开安全更新。这里选择用系统
  自带的，并把要求写进 `manifests/runtime-manifest.json`。
- CI 在 `fedora:42` 容器里编译（glibc 2.41），所以产物的 glibc 上限是 2.41，
  在 Fedora 42–45 上都能跑。构建机的 glibc 决定兼容下限，这一点写进了 build-info。

### 4.3 一致性（这是 x86_64 上唯一被上游漏掉的验证）

上游 README 明确说 x86_64 只确认能编译。本包因此：

1. 本机跑了 `kart-native/tests/mathcheck`（Node 生成输入，C++ 校验）：
   13 个函数 × 40 万组，**0 处不同**；
2. CI 里跑 `tests/run-parity.py`（需要游戏资源）：JS 与 C++ 逐拍对比位置、速度、
   气量、圈数、观测、奖励，只要有差异就整包标记为「C++ 引擎未验证」，并且
   `configs/ppo.yaml` 保持 `engine: js`。

不把「能编译」说成「已验证」。

---

## 5. 系统库与 RPM

| 需要什么 | 从哪来 | 是否打包 |
|---|---|---|
| glibc ≥ 2.41（C++ 引擎） | Fedora 自带 | 否 |
| libstdc++ / libgcc | Fedora 自带（`libstdc++`、`libgcc`） | 否 |
| libm | glibc | 否 |
| CUDA Runtime | torch 的 `nvidia-*` pip wheel | 是（在 wheel 里） |
| CUDA Toolkit | **不需要**（没有自己编译 CUDA kernel） | 否 |
| NVIDIA 驱动 | **用户机器**（`nvidia-smi` 实测 620.85.02） | 否 |
| Python / Node 的自身依赖 | 官方独立构建，自带 | 是 |

`offline/system-rpms/` 因此只有一份说明（`README.md`），没有 RPM。安装器对缺库的
处理是**报告并停下**（`doctor.sh` 用 `ldd` 查，提示 `dnf provides`），不会静默
`dnf install`、不会强制降级。

---

## 6. 游戏资源（版权边界）

### 6.1 实际需要什么

训练读取的两处：

1. `webclone/site/__p3553/resources`（367 KiB，JSON，资源索引）与
   `webclone/site/__p3553/archive-index`（6.6 MiB，压缩的归档索引）；
2. `webclone/site/p3553/*.rho5`、`*.rho` —— **1930 个容器，3.49 GiB**，仓库里用
   Git LFS 存放（`mirror/p3553/`）。

`KART_RESOURCE_ROOT` 环境变量可以让训练器从任意根目录找 `webclone/site`
（`bench/rho-extract.ts:14`、`bench/track-info.ts:24`），这是本包「不复制资源」的
技术基础。

### 6.2 能不能再分发

不能。

- 仓库根 `README.md`：「`mirror/` Resources… Copyright in these resources belongs to
  their original owners.」「What is not open source / Copyright: They are decompiled or
  reconstructed from someone else's software.」
- `kart-train/README.md`：「资源包和赛道预览图来自游戏发行包，版权归原权利人，只供
  自己研究和离线运行，不要公开传播。」

所以本包：

| 内容 | 处理 |
|---|---|
| `__p3553` 的两个索引文件（本来就是仓库里的明文小文件） | 随包发布，训练器要靠它定位 |
| `p3553` 容器 | **不发布**，由玩家导入，`import-resources.sh` 校验 sha256 |
| `mirror/assets/index-*.js`（原游戏发布包 4.9 MiB） | 不发布 |
| `track-img/`、`kart-img/`（游戏美术派生图） | 不发布 |
| `result_r01.ksv`（导出幽灵用的外观文件，来自游戏录像） | 不发布；缺失只影响 `--ksv` 导出幽灵，不影响训练 |
| `practiceV1-param.xml` | 随包（仓库内的练习车参数，训练默认车型要用） |

资源清单（1930 个文件名 + size + sha256）来自
`kart-train/webclone/probe2/___p3553_resources.json`，本包把它转成
`manifests/asset-manifest.json`，导入脚本按它校验。

### 6.3 玩家怎么拿到资源（三种，全部离线可用）

1. 自己的 KartSim 检出：`git lfs install && git lfs pull --include='mirror/p3553/**'`
2. `python webclone/fetch_packs.py`（从 kartweb.app / GitHub LFS 拉，逐个校验 sha256）
3. 任何别的机器上下好，用 U 盘拷 `p3553/` 过来

`import-resources.sh` 会识别「只有 130 字节的 git-lfs 指针」并给出对应命令——这是
目标机器上最常见的失败，提前拦掉。

---

## 7. 运行时网络请求清单

审查了 `kart-train/webclone/**/*.py` 里所有 `urllib`/`socket`/`http` 使用：

| 位置 | 什么时候联网 | 训练链路是否经过 |
|---|---|---|
| `rl/train.py` | 无（只有 `--remote-workers` 的本机监听/连接） | — |
| `bench/env-server.ts`（→ `env-server.mjs`） | 无，只读本地文件 | — |
| `rl/coach.py` | 「AI 教练」调用 DeepSeek / OpenAI API | 否（面板功能，需手动填 Key） |
| `rl/panel_updates.py` | 用户自己填的版本文件 URL | 否（面板功能） |
| `rl/panel.py` / `panel_services.py` | 本机 127.0.0.1 端口 | 否 |
| `farm/worker.py`、`farm.py` | 本机或局域网 TCP | 否（本包不用多机） |
| `mirror.py`、`fetch_packs.py`、`setup_env.py`、`upstream_src.py` | 下载资源/源码 | 否（本包的安装脚本不调用它们） |
| `live/live.py` | 本机 8895 | 否（浏览器 AI 驾驶页） |

**结论：训练核心零网络。** 本包的 `train.sh` / `evaluate.sh` / `benchmark.sh` 只调用
`train.py`，不触发上面任何一条。

---

## 8. 浏览器 / 渲染

| 功能 | 需要浏览器 | 本包是否提供 |
|---|---|---|
| 训练（`train.py`） | 否 | 是 |
| 独立评测（`train.py --race`） | 否 | 是 |
| 比赛回放 / 3D 预览（`race-viewer/`、`map-viewer/`） | 是（Vite + three.js） | 否（代码在，没打包前端构建产物） |
| 训练面板（`rl/panel.py`，8890） | 是 | 否（不在离线训练路径；代码保留） |
| 游戏本体 / AI 驾驶页（`live/`，8895） | 是 | 否（需要浏览器与资源） |

任务书要求「训练核心必须无浏览器 UI 依赖」——上游本来就满足，本包只是不去打包那些
用不上的前端部分。

---

## 9. 测试与 Benchmark 现状

### 9.1 上游测试

`kart-train/webclone/run_tests.py` 按 9 组跑：

| 组 | 需要什么 | 本包 CI 是否跑 |
|---|---|---|
| `webclone` | 无（其中 `test_launchers` 假设 `/usr/bin` 里没有 npm） | 跑（启动器测试已做 hermetic 修正） |
| `rl`（34 个模块） | numpy、torch（CPU 够） | 跑 |
| `live` | node + jsdom 类测试 | 跑 |
| `farm` | numpy、torch | 跑 |
| `bench`（18 个 node 脚本） | node + npm 依赖 | 跑 |
| `race-viewer`、`race`、`map-viewer` | node + 前端 | 跑 |
| `setup-check` | 无 | 跑 |
| `kart-native/tests/*` | C++ 编译器 + node | 单独跑（mathcheck 无资源；run-parity 需要资源） |

本机实际执行（无 numpy/torch、无 node_modules，只有标准库）：

```
$ python3 webclone/run_tests.py --only webclone
Ran 35 tests in 1.06s
FAILED (failures=1, errors=1)
  - ERROR test_appearance: ModuleNotFoundError: numpy   （本机没装 numpy，CI 会装）
  - FAIL  test_node_must_be_...npm: 本机 /usr/bin/npm 也在 PATH 上（测试假设不成立）
$ node kart-native/tests/mathcheck.mjs 400000 | ./build/mathcheck
13 个函数，每个约 40 万组输入，0 different
```

第二个失败是**测试自身的可移植性问题**：它把 `PATH` 设为 `<tmp>:/usr/bin:/bin`
后删掉自己造的假 `npm`，本机真实的 `/usr/bin/npm` 又把它找到了。CI runner 也可能
如此。本包把它改成用一批 coreutils 符号链接构成的隔离 `PATH`，让测试真正只看到
假程序（只改测试文件，不碰任何运行逻辑）。

### 9.2 性能数据的来源

上游 README 里的「快 3.8 倍 / 决策数 +54%」是 macOS 上的实测。本包不复制这些数字，
`BENCHMARK-REPORT.md` 只写 `scripts/benchmark.sh` 在**目标机器**上跑出来的
`progress.csv` 中位数，以及 `nvidia-smi` 的读数；测不到就写「未测到」。

---

## 10. 离线可行性判定

| 能力 | 判定 | 缺口 |
|---|---|---|
| 离线安装 Python 环境 | ✅ 可完全离线 | 需要包内的 python-build-standalone + cp311 wheel 全集 |
| 离线安装 JS 依赖 | ✅ 可完全离线 | 需要 npm 缓存（`npm ci --offline`） |
| 离线构建 JS 模拟服务器 | ✅ 可完全离线 | 需要 esbuild（在 npm 缓存里） |
| 离线运行物理模拟 | ✅ | 需要资源容器（由玩家导入） |
| 离线 PPO 训练 | ✅ | 同上；CPU 或 CUDA 都行 |
| 离线评测 / 断点续训 | ✅ | 同上 |
| 离线 CUDA | ⚠️ 依赖用户驱动 | wheel 内有 CUDA Runtime；驱动必须 ≥ 570.26、CC ≥ 7.5 |
| 离线 TensorBoard | ❌ 不适用 | 上游没有 TensorBoard 集成 |
| 离线游戏资源 | ❌ 不能分发 | 版权；玩家自备，脚本校验 |
| 真实 Fedora 主机 GPU 验证 | ⚠️ CI 无 GPU | CI 只能验证 CPU 训练；GPU 部分标记未验证，除非在目标机自测 |

---

## 11. 与任务书的差异（为什么）

| 任务书要求 | 本项目实际 | 处理 |
|---|---|---|
| 用 `uv` 管理环境 + 锁文件 | 上游用 `pip`，只有下限约束 | 本包用 uv 建环境与安装；CI 生成 `requirements.lock` 固定版本 |
| 包含 Gymnasium | 上游自研 PPO，不用 Gymnasium | 不打包，文档说明 |
| 包含 TensorBoard | 上游无此集成 | 不打包，文档说明 |
| Node.js **或** Bun | 只用 Node 22+ | 只打 Node |
| `configs/ppo.yaml` | 上游只有 argparse | 新增薄配置层，键与 `add_argument` 一一对应，未知键报错 |
| `scripts/train.sh` 等 CLI | 上游只有 `python train.py` | 新增包装脚本，不改上游 |
| Fedora 版本固定 | 上游无 | 固定 Fedora 42+（CI 在 fedora:42 编译） |
| 资源可再分发 | 不可 | 导入机制 + sha256 校验 |

---

## 12. 打包决策记录

1. **不用 PACKED 模式**（`rl/env-server.mjs` 就在原地的那种「训练包」）。PACKED 需要
   预先抽出地图文件（`.1s`）和 `kart-profiles.json`，两者都是从游戏资源派生的内容，
   等于变相再分发资源。所以随包给 `client/` 源码，在目标机器上用本地 esbuild 构建。
2. **venv 放在 `kart-train/.venv`**，因为 `config.VENV`、`worker.runtime_python()`
   都这么约定，改路径会牵动上游代码。
3. **资源用符号链接**：`assets/p3553 → 你的资源目录`，`kart-train/webclone/site → assets/`。
   3.5 GiB 不复制，移动包以后重跑 `import-resources.sh` 即可。
4. **CUDA wheel 单独分卷**：cu128 的 torch + `nvidia-*` 合计超过 GitHub Release 单文件
   2 GiB 上限，只能拆包；`scripts/join-wheels.sh` 负责合并。
5. **默认 `engine: js`**：C++ 引擎在 x86_64 上游没有运行记录，只在本包 CI 里验证；
   验证通过前不把它设成默认。
6. **GLIBC 不打包**：见 §4.2。
