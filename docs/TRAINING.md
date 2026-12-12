# 训练、续训、评测、Benchmark

所有命令都在包根目录执行，全部离线，全部无浏览器。底层就是上游的
`kart-train/webclone/rl/train.py`，本包的脚本只负责配置翻译和前置检查。

## 0. 先看一眼

```bash
./scripts/train.sh --config configs/ppo.yaml --dry-run
```

打印最终会执行的命令行，不启动任何东西。配置里写错键名会在这里报错。

```bash
./scripts/train.sh --list-maps
```

列出 `maps.json` 里 `trainable` 的地图（本仓库当前 299 张可用，其中 195 张在面板里
开放；`--list-maps` 按 maps.json 的实际内容输出）。

## 1. 训练

```bash
./scripts/train.sh --config configs/ppo.yaml
```

- 配置：`configs/ppo.yaml`，键与 `train.py` 的 `--参数` 一一对应（下划线 ↔ 连字符）。
  不认识的键直接报错，不会被悄悄忽略。
- 任务名：不给 `--name` 时自动生成 `<地图>-<UTC 时间>`，避免覆盖旧任务。
- 运行目录：`kart-train/webclone/rl/runs/<名字>/`
  - `log.txt`：人类可读的每轮输出（含 `RESULT`、`RACE` 行）
  - `progress.csv`：`round, decisions, hours, fps, episode_m_per_s, ..., entropy, kl, value_loss, race_s, best_s`
  - `config.json`：训练器自己写下的全部参数
  - `offline-config.yaml` + `environment.json`：本包额外写的「用了哪个配置、哪个包版本、
    哪个 commit、什么机器、哪个资源目录」
  - `best.pt` / `last.pt` / `farthest.pt`：最好成绩 / 最后一轮 / 跑得最远

### 调整规模

默认按 16 GiB 内存 / RTX 2060 6 GiB 定：

```yaml
workers: auto   # CPU 核数的 3/4，最多 8 个模拟进程
envs: auto      # 每个进程的赛车数，默认把总通道数控制在 64 条
pipeline: 2
repeat: 2       # 每 2 个物理拍（32 ms）决策一次 = 31.25 Hz
```

想加大：`--workers 6 --envs 24`（命令行覆盖配置）。总通道 = workers × envs，
16 GiB 机器上不要超过 128；**默认不会开 128 个环境**。

### 物理引擎

```bash
./scripts/train.sh --config configs/ppo.yaml --engine native
```

- `js`（默认）：上游默认，验证最充分。
- `native`：C++ 引擎，同样结果、快 2–5 倍。**上游没有在 x86_64 上运行过**，本包在 CI
  里补做了逐拍对比；`native_engine.py` 遇到无法用 C++ 跑的比赛会自动退回 JS 并写日志。
- 想先看差距：`./scripts/benchmark.sh --engine both`。

### 断点续训

```bash
./scripts/train.sh --config configs/ppo.yaml --name my-run --resume
```

`--resume` 默认从 `best.pt` 续（更稳），要明确用 `last.pt` 就加 `--resume-last`。
地图、车型、改装、速度版本、决策频率必须和原来一致，否则 `train.py` 会拒绝并说明原因。

### 从别的模型起步

```bash
./scripts/train.sh --config configs/ppo.yaml --name new-run \
  --init kart-train/webclone/rl/runs/old-run/best.pt
```

`--init` 会重置计数器和最好成绩，适合换图、换车、换改装。

### 中途停止

```bash
touch kart-train/webclone/rl/runs/my-run/STOP
```

当前轮结束后保存并退出（`best.pt`、`last.pt` 都在）。

## 2. 单独评测

```bash
./scripts/evaluate.sh --checkpoint kart-train/webclone/rl/runs/my-run/best.pt
```

地图、车型、改装、模式、速度版本、决策频率都从 checkpoint 里读，保证和训练时一致；
命令行可以覆盖（`--map`、`--races 5`、`--kart 1587`）。输出：

```
RESULT map=village_R01 laps=3 deterministic: outcome=finished time=97.79 s progress=2140 m ...
RESULT map=village_R01 laps=3 sampled:       outcome=finished time=98.05 s ...
```

第一场是确定性的（argmax），后面是采样。评测不训练、不改模型，写进新的
`runs/eval-<地图>-<时间>/`。

## 3. Benchmark

```bash
./scripts/benchmark.sh                        # JS + C++ 各 3 分钟
./scripts/benchmark.sh --hours 0.02 --engine js
./scripts/benchmark.sh --out ./my-benchmark
```

产出 `BENCHMARK-REPORT.md`（在 `--out` 目录）：

- 决策/秒取 `progress.csv` **最后五轮的中位数**，是训练自己记录的数字；
- 显卡、驱动、内存核数取自 `nvidia-smi` 与 `/proc/meminfo`；
- 测不到就写「未测到」，不填估算值。

## 4. 训练配置怎么工作的

```
configs/ppo.yaml ──► offline/kartsim_offline/config ──► train.py --参数 ...
```

- 选项表是**从 `train.py` 源码里扫出来的**（`add_argument("--...")`），所以上游加了
  新参数，本包自动就认识；写错的键会立刻报错。
- `auto` 只对 `workers` / `envs` / `torch_threads` 有效，其余选项写 `auto` 会被忽略并
  给出提示。
- 布尔选项按源码里的类型翻译：`store_true` 型（例如 `resume`）为真才加；带
  `--no-` 的（例如 `finish_aware`）在假时自动加 `--no-finish-aware`。

## 5. 日志与可视化

上游没有 TensorBoard 集成，所以这个包也没有。

- 看曲线：`progress.csv`（任何表格软件都能读）；
- 看训练过程：`log.txt` 里每轮的 `fps`、`kl`、`value_loss`、`race_s`、`best_s`；
- 要 TensorBoard：自己把 `progress.csv` 转成 event 文件，或者装 `tensorboard` 后按
  CSV 画——这不在本包范围内，也不假装支持。

## 6. 训练产物与导出

| 文件 | 内容 |
|---|---|
| `best.pt` | 最好一次计时赛的权重（续训默认用它） |
| `last.pt` | 最后一轮的权重 + 优化器状态 |
| `farthest.pt` | 跑得最远的权重（一直不完赛时有用） |
| `*.ksv` | `--evolution` 开启时，每次刷新最好成绩会存一份幽灵录像，可导入网页版游戏 |

导出成游戏能用的指法/幽灵文件属于上游功能（`rl/export_policy.py`、`--ksv`），需要
游戏资源里的 `result_r01.ksv` 作为外观模板；缺它时只影响导出，不影响训练与评测。
