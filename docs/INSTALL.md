# 安装（Fedora x86_64）

## 你将得到什么

| | 是否需要网络 |
|---|---|
| 安装训练环境（Python 3.11、numpy、torch、Node.js 22、npm 依赖） | 不需要 |
| 训练、评测、Benchmark、断点续训 | 不需要 |
| 游戏资源容器（p3553，约 3.5 GiB） | **需要你自己提供**（版权原因，见 §4） |

这个包不含 NVIDIA 驱动，也不会升级它。

## 1. 要求

- Fedora 42–45，x86_64
- 8 GiB 空闲磁盘（装完约 6–9 GiB，CUDA 版更大：约 12 GiB）
- Python 3.10+（只用它跑安装脚本；训练环境是包内自带的 3.11）
- Node.js 不需要预装：包内自带
- 可选：NVIDIA 驱动 570.26 以上（RTX 2060 = CC 7.5，满足）；没有显卡就用 CPU

## 2. 下载

Release 页面的文件：

| 文件 | 用途 | 大小 |
|---|---|---|
| `kartsim-train-fedora-x86_64-vX.Y.Z.zip` | 主包：代码、C++ 引擎、Python 3.11、Node、npm 缓存、**CPU 版** torch | 约 0.4–0.9 GiB |
| `kartsim-wheels-cuda128-cp311-vX.Y.Z.zip.part000..N` | **CUDA 版** torch + CUDA 运行库 | 约 2–3.5 GiB，分成多卷 |
| `SHA256SUMS` | 所有资产的校验值 | 几 KiB |

- 只用 CPU：只下载主包，直接装。
- 用 RTX 2060：主包 + CUDA 分卷。分卷超过 GitHub 单文件 2 GiB 的限制，所以拆开了，
  用 `scripts/join-wheels.sh` 合并。

> CUDA 版和 CPU 版的 wheel 不能混在同一个目录里：CUDA 版放
> `offline/python-wheels-cuda/`，主包里的 CPU 版放 `offline/python-wheels/`。
> 安装器按 `--cuda` 或有没有显卡自动选。

## 3. 解压、校验

```bash
unzip kartsim-train-fedora-x86_64-vX.Y.Z.zip
cd kartsim-train-fedora-x86_64-vX.Y.Z

# 下载的 zip 先和 Release 上的 sha256 核对
sha256sum -c kartsim-train-fedora-x86_64-vX.Y.Z.zip.sha256

./scripts/verify-package.sh
```

`verify-package.sh` 会按 `manifests/SHA256SUMS` 逐个文件校验，并检查 wheel 清单。
它不联网、不写文件。任何一项不符就停下——不要安装。

## 4. 导入游戏资源（唯一需要你自备的东西）

资源容器是原游戏的数据，版权不属于本项目，所以不在公开包里。三种来源，任选：

**A. 你已经有 KartSim 仓库**

```bash
cd ~/KartSim
git lfs install
git lfs pull --include='mirror/p3553/**'
cd -                                     # 回到解压出来的包目录
./scripts/import-resources.sh --mirror ~/KartSim/mirror
```

**B. 用仓库自带的下载脚本**

```bash
cd ~/KartSim/kart-train && python3 webclone/fetch_packs.py   # 会逐个校验 sha256
cd - && ./scripts/import-resources.sh --mirror ~/KartSim/kart-train/webclone/site
```

**C. 从别的机器拷过来**

把 `p3553/` 目录拷到本机任意位置，然后：

```bash
./scripts/import-resources.sh --mirror /path/to/p3553
```

脚本会：

1. 按 `manifests/asset-manifest.json` 抽查 24 个容器的 sha256（`--full` 校验全部 1930 个）；
2. 识别「130 字节的 git-lfs 指针」并告诉你该跑哪条命令；
3. 把 `assets/p3553` 做成指向资源的符号链接（`--copy` 则复制）；
4. 把 `kart-train/webclone/site` 指向 `assets/`。

资源可以后补：安装不需要它，训练才需要。

## 5. 安装

```bash
./scripts/install-offline.sh
```

它会依次：

1. 校验包；
2. 检查 Fedora / 架构 / glibc / 磁盘，有阻塞问题就停；
3. 用 `offline/python/bin/python3` 建 `kart-train/.venv`；
4. 用 `uv pip install --no-index --find-links offline/python-wheels -r manifests/requirements.lock`
   装 numpy + torch（**不访问 PyPI**）；
5. `npm ci --offline --cache offline/node-packages/cache`（**不访问 npm registry**）；
6. 用 esbuild 构建 `env-server.mjs`（不需要游戏资源）；
7. 写 `offline/install-state.json`，最后打印体检报告。

常用开关：

| 开关 | 作用 |
|---|---|
| `--cuda` / `--cpu` | 声明预期模式；与 wheel 不符会报错/提醒 |
| `--python PATH` | 指定解释器（一般不用） |
| `--force` | 重建 `.venv` |
| `--skip-npm` / `--skip-warm` | 跳过 JS 部分（调试用） |
| `--skip-verify` | 跳过包校验（不推荐） |

装好以后**再也不需要网络**。

## 6. 体检

```bash
./scripts/doctor.sh
```

会逐项报告：系统、glibc、磁盘、Python、wheel、Node、C++ 引擎与动态库、NVIDIA 驱动与
算力、`.venv` 里的 torch/CUDA、资源索引与容器、JS 模拟服务器。

- `[错误]`：必须解决；
- `[警告]`：降低能力（例如没有显卡只能 CPU、资源没导入）；
- 每项都写明它挡住的是「安装」「CUDA」还是「训练」。

## 7. 第一次训练

```bash
./scripts/train.sh --config configs/ppo.yaml --hours 0.05     # 3 分钟验证环境
./scripts/train.sh --config configs/ppo.yaml                  # 正式训练
```

日志在 `kart-train/webclone/rl/runs/<名字>/log.txt`，曲线数据在 `progress.csv`，
模型是 `best.pt` / `last.pt`。

## 8. 卸载

```bash
./scripts/uninstall.sh            # 删 .venv、构建副本、node_modules
./scripts/uninstall.sh --purge    # 连训练结果一起
```

不会动 `assets/`（你的资源）和 `offline/`（离线依赖）。

## 9. 没有离线包时（有网络的机器）

```bash
./scripts/install-online.sh          # 自动选 CUDA/CPU
./scripts/install-online.sh --cpu
```

装完同样可以断网运行。
