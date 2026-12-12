# 常见问题

先跑 `./scripts/doctor.sh`。下面按它的报错顺序组织。

## 安装

### `[错误] Python wheels：… 里没有 wheel`

这个包没带 Python 依赖（有些发布只给代码）。三个选择：

1. 下载同版本的 `kartsim-train-*-wheels.zip` 分卷，用 `scripts/join-wheels.sh` 合并，
   解开后把 `*.whl` 放进 `offline/python-wheels/`；
2. 在有网的机器上跑 `./scripts/install-online.sh`，再把整个目录拷过来；
3. 换一个带 wheel 的发布包。

### `wheel 目录里没有给 cp315 的包`

包里的 wheel 是给包内 Python 3.11 编译的，但你的环境用的是系统 Python 3.15。
不要用系统 Python：

```bash
./scripts/install-offline.sh --python "$PWD/offline/python/bin/python3"
```

（正常情况下安装脚本会自动选它；出现这条说明 `offline/python/` 缺失或被删了。）

### `这台机器有阻止安装的问题`

看上面 `[错误]` 行。常见：

| 报错 | 原因 | 处理 |
|---|---|---|
| 系统架构不是 x86_64 | 这是 x86_64 包 | 换对应架构的包 |
| glibc 太旧 | Fedora < 42 | 升级系统 |
| 磁盘空间不足 8 GiB | 空间不够 | 清理；CUDA 版需要约 12 GiB |
| 包内容缺少 … | 解压不完整 | 重新解压/重新下载 |
| wheel 校验失败 | 文件被改动 | 重新下载 |

### `npm ci --offline 失败`

缓存不完整（下载时断过）或 `client/package-lock.json` 与缓存不匹配。重新下载整个
ZIP；或者在有网机器上 `./scripts/install-online.sh` 后把目录整体拷过来。

### `policy 的 82 维观测` / `checkpoint uses a retired observation layout`

用了别的版本训练出来的模型。上游升级过观测布局（82 维），旧模型不能直接续训。用
新版本重新训练，或用产生该模型的版本评测。

## 资源

### `游戏资源还没导入`

```bash
./scripts/import-resources.sh --mirror /你的/KartSim/mirror
```

### `N 个文件是 git-lfs 指针而不是资源本体`

你的 KartSim 检出没拉 LFS 实体。在**那个仓库**里：

```bash
git lfs install
git lfs pull --include='mirror/p3553/**'
```

判断方法：`ls -l mirror/p3553 | head`，正常文件是几百 KiB 到几 MiB，指针只有 130 字节。

### `sha256 与资源清单不符`

资源版本不对（不是 p3553），或者文件损坏。用 p3553 版本的资源；`--full` 能定位具体
是哪几个文件。

### 某一张图训练时报错，别的图正常

资源容器缺了那一张图对应的包。`import-resources.sh` 会提示缺哪些；补齐即可。地图是否
可训练另有准入规则（`maps.json` 的 `trainable`、`--list-maps` 输出）。

## CUDA / 显卡

### `torch 带 CUDA x，但本机用不了`

驱动太旧或没有 NVIDIA 显卡。cu128 的 wheel 需要 **570.26 以上**的驱动。检查：

```bash
nvidia-smi --query-gpu=name,driver_version,compute_cap --format=csv
```

RTX 2060 是 CC 7.5，满足要求，所以问题通常在驱动版本。本包**不会**替你升级驱动。

不想升级驱动也能训练：`device: cpu`，只是慢。

### `CUDA 张量：cuda 可用但矩阵乘结果不对`

显卡或驱动不稳定（超频、显存错误、驱动 bug）。先跑：

```bash
kart-train/.venv/bin/python -c "import torch;x=torch.ones(512,512,device='cuda');print((x@x).sum().item())"
```

期望 `134217728.0`。不对就先回退驱动版本或关掉超频。

### 想强制 CPU

```bash
./scripts/train.sh --config configs/ppo.yaml --device cpu
```

## 训练

### `this run already has a checkpoint; use --resume`

同名任务已经存在。续训加 `--resume`，或者换个名字。

### `--resume must keep the checkpoint's --repeat`

决策频率必须和原来一致（模型的动作分布是按这个频率学的）。换频率就换新名字 +
`--init`。

### 按钮/面板相关的问题

这个包不带面板（8890 端口的浏览器界面），训练是纯命令行的。面板在上游仓库里，需要
浏览器和完整的 `webclone/site`，不属于离线训练路径。

### 训练很慢

1. 确认在用显卡：`log.txt` 第一行有 `device=cuda`；`device=cpu` 说明回退了。
2. `workers × envs` 是否合理：16 GiB 机器别超过 128 条通道。
3. 试试 C++ 引擎：`--engine native`（先 `./scripts/benchmark.sh --engine both` 看差距）。
4. `--torch-threads` 默认自动；CPU 训练时设成物理核数的一半左右通常最快。

### 想看它到底在跑什么

```bash
tail -f kart-train/webclone/rl/runs/<名字>/log.txt
```

每轮一行，包含 `fps`、`kl`、`value_loss`，以及每 `eval_every` 轮一次的计时赛结果。

## 校验与卸载

### `verify-package.sh` 报文件缺失

解压不完整（中断、磁盘满）。重新解压；`unzip -t` 可以检查 ZIP 本身。

### 想彻底重来

```bash
./scripts/uninstall.sh --purge
./scripts/install-offline.sh
```

`assets/` 和 `offline/` 不会被删，不用重新导入资源。
