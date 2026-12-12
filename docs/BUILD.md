# 构建与发布

这个包由 `.github/workflows/release-offline.yml` 在 GitHub Actions 上构建，也可以在
本机手工构建（下面是同样的命令）。仓库里不需要提交任何二进制或 wheel。

## 1. 流水线结构

```text
audit ──┐
native ─┼─► package ─► offline-test ─► release（只有 tag / 手动发布时）
wheels ─┤
node ───┤
rpms ───┘
tests ──┘
```

| Job | 做什么 | 产出 |
|---|---|---|
| `audit` | 依赖清单/锁文件/版权边界/敏感信息/配置键/脚本语法 | `audit.json` |
| `native` | 在 `fedora:42` 容器里编译 `kart-native-env`，`ldd`、符号版本、`mathcheck` 对比 | `kart-native-env`、`native.json` |
| `python-wheels` | 下载 cp311 的 numpy + torch（CPU 与 cu128 两套），生成 `requirements.lock`，在干净环境里离线装一遍 | wheel 目录、`python.json` |
| `node-runtime` | 下载官方 Node 22，`npm ci` 生成离线缓存，再用 `--offline` 验证 | `node/`、`npm-cache.tar`、`node.json` |
| `rpms` | 在 Fedora 容器里检查动态库闭包 | `rpms.json`（当前为空） |
| `physics-tests` | `tsc --noEmit` + client 的 physics/driving 测试 | `physics-tests.json` |
| `training-tests` | `webclone/run_tests.py` 全部分组 | `training-tests.json` |
| `package` | 组装目录、写 manifests、生成 SHA256SUMS、打 ZIP | ZIP + `.sha256` |
| `offline-test` | 把 ZIP 解到 `--network none` 的 Fedora 容器里，装、训练、评测 | `offline-test.json` |
| `release` | 汇总报告、按需拆分大文件、发布 Release | Release 资产 |

`docs/OFFLINE-REPORT.md` 由 `offline-test.json` 等结果**生成**，不是手写的。

## 2. 触发

```yaml
on:
  push: { tags: ['v*'] }        # 发布
  pull_request:                 # 只构建和测试，不发布
  workflow_dispatch:            # 手动，可指定版本与是否发布
```

PR 永远不会发布 Release。已存在的同名 Release 不会被覆盖（`gh release view` 先检查）。

## 3. 本机手工构建

需要：git、Python 3.10+、能联网（只用于下载 wheel/Node/uv/CPython，构建产物本身离线）。

```bash
# 1) 依赖产物（各 Job 做的事）
mkdir -p /tmp/kartsim/{wheels,cuda,node,python,bin}
#    … 见 workflow 里的命令，或者直接下载一个已有 Release 的产物

# 2) 组装
PYTHONPATH=offline python3 -m kartsim_offline build \
  --dest /tmp/kartsim/out \
  --version 1.0.0 \
  --commit "$(git rev-parse --short HEAD)" \
  --native kart-native/build/kart-native-env \
  --wheels-dir /tmp/kartsim/wheels \
  --node-dir /tmp/kartsim/node \
  --python-dir /tmp/kartsim/python \
  --uv /tmp/kartsim/bin/uv \
  --npm-cache /tmp/kartsim/npm-cache.tar \
  --fedora 42
```

产物：`/tmp/kartsim/out/kartsim-train-fedora-x86_64-v1.0.0/`（目录）、同名 `.zip`、`.zip.sha256`。

## 4. 包里放什么、不放什么

放：

- `client/`、`kart-train/`、`kart-native/` 的**受版本控制**文件（`git ls-files`），
  自动排除 `.venv`、`node_modules`、`runs/`、`local/`、`site/`、`KartSim-src/`、`dist/`；
- `offline/kartsim_offline/`（安装与检查工具）；
- `mirror/__p3553/{resources,archive-index}`（本来就公开的小索引）；
- `bin/kart-native-env`、`bin/uv`、`offline/{python,node,python-wheels,node-packages}`。

不放（`offline/kartsim_offline/util.py:EXCLUDED_*` 里有明确列表）：

- `mirror/p3553/**`（3.5 GiB 游戏资源，版权）；
- `kart-train/webclone/rl/{track-img,kart-img}`（游戏美术派生图）；
- `mirror/assets/index-*.js`（原游戏发布包）；
- 任何 `.git`、`node_modules`、虚拟环境、训练结果。

## 5. 可复现性

- 文件时间戳在 ZIP 里固定为 `2020-01-01`，顺序按路径排序；
- wheel、Node、CPython、uv 的版本全部记录在
  `manifests/dependency-manifest.json`，每个 wheel 有 sha256；
- `manifests/build-info.json` 记录 commit、构建时间、Fedora 目标版本、编译器、
  ELF 符号版本；
- 同一份输入（同 commit + 同依赖产物）打出的 ZIP 内容一致；时间戳只影响
  `build-info.created`。

## 6. 大文件与分卷

GitHub Release 单个资产上限 2 GiB。cu128 的 torch + `nvidia-*` 合计超过这个值，所以：

- 主 ZIP 只带非 CUDA 的全部内容；
- CUDA wheel 另存 `kartsim-train-*-cuda-wheels.zip`，超过阈值时用
  `split -b 1800M -d --suffix-length=3` 切成 `.part000…`；
- 用户侧用 `scripts/join-wheels.sh` 合并。

## 7. 修改测试行为的地方

只有一处上游文件被改过：`kart-train/webclone/test_launchers.py`。
它的 `PATH` 原本是 `<临时目录>:/usr/bin:/bin`，删掉自己造的假 `npm` 之后仍能从
`/usr/bin` 找到真的 npm，于是「没有 npm 就要报错」这条在 Fedora 和多数 CI runner 上
永远失败。改成用几个 coreutils 符号链接构成的隔离 `PATH`，只影响测试本身。
