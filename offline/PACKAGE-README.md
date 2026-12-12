# KartSim 训练环境（Fedora x86_64 离线包）

这个包让一台 Fedora x86_64 电脑在**没有网络**的情况下安装并训练 KartSim 的 AI：
原版物理模拟、PPO 训练、断点续训、独立评测、Benchmark，全部命令行，不需要浏览器。

```bash
unzip kartsim-train-fedora-x86_64-vX.Y.Z.zip
cd kartsim-train-fedora-x86_64-vX.Y.Z

./scripts/verify-package.sh                  # 1. 校验完整性
./scripts/import-resources.sh --mirror ~/KartSim/mirror   # 2. 导入游戏资源（见下）
./scripts/install-offline.sh                 # 3. 安装（不联网）
./scripts/doctor.sh                          # 4. 体检
./scripts/train.sh --config configs/ppo.yaml # 5. 训练
```

## 三种“离线”分别是什么

| | 是否需要网络 | 说明 |
|---|---|---|
| 安装 | **不需要** | Python 3.11、numpy、torch、Node.js 22、npm 依赖都在包内 |
| 运行与训练 | **不需要** | 模拟、训练、评测、TensorBoard 替代日志全部在本机 |
| 游戏资源 | **需要你自己提供** | 3.5 GiB 的资源容器有版权，不在公开包里 |

游戏资源（`p3553` 容器）是这个包唯一的外部依赖。它必须来自你自己的 KartSim 检出
（`git lfs pull`）或 `webclone/fetch_packs.py`。`import-resources.sh` 会按 sha256
校验，并把目录链接进包内，不复制、不上传。

没有资源也能装，但训练会停下来告诉你缺什么。

## 目录

```text
bin/          kart-native-env（C++ 物理引擎）、uv、node
client/       游戏前端源码（训练用的 JS 模拟服务器从这里构建）
kart-train/   训练程序（webclone/rl/train.py）与它的文档
kart-native/  C++ 引擎源码
assets/       __p3553 索引（随包）+ p3553 容器（你导入）
configs/      ppo.yaml：默认训练配置
offline/      python（独立 3.11）、python-wheels（CPU）、python-wheels-cuda、node、node-packages
manifests/    构建信息、依赖清单、运行清单、资源清单、SHA256SUMS
scripts/      install / doctor / train / evaluate / benchmark / uninstall
docs/         INSTALL、TRAINING、TROUBLESHOOTING、OFFLINE_AUDIT、OFFLINE-REPORT、BUILD
```

## 先读哪一份

- 第一次安装：[docs/INSTALL.md](docs/INSTALL.md)
- 怎么训练、怎么续训、怎么评测：[docs/TRAINING.md](docs/TRAINING.md)
- 出问题：[docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md)
- 这个包到底能离线到什么程度：[docs/OFFLINE-REPORT.md](docs/OFFLINE-REPORT.md)
- 打包依据（依赖从哪来、版权边界、为什么没有 TensorBoard）：[docs/OFFLINE_AUDIT.md](docs/OFFLINE_AUDIT.md)

## 版权

训练程序与引擎是 [KartSim](https://github.com/kbl13350/KartSim) 仓库的一部分；
游戏资源与美术素材版权属于原权利人，这个包不含它们。详见 `LICENSE`。
