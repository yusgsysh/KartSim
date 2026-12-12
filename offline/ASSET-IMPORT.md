# 把游戏资源放进这个目录

`assets/p3553/`（资源容器）**故意不在包里**。

训练要读游戏（跑跑卡丁车 p3553）的资源容器，约 3.5 GiB、1930 个文件。这些资源
的版权属于原权利人，不能被放进公开发布的 ZIP，所以安装包只带读取它们需要的两个
索引文件（`../__p3553/resources`、`../__p3553/archive-index`），容器由你自己提供。

## 用脚本导入（推荐）

如果你已经有 KartSim 仓库（或者已经用 `kart-train/webclone/fetch_packs.py`
下好了资源）：

```bash
./scripts/import-resources.sh --mirror ~/KartSim/mirror
```

脚本会：

1. 找到 `mirror/p3553/`；
2. 按 `manifests/asset-manifest.json` 里的 sha256 抽查容器（`--full` 校验全部 1930 个）；
3. 识别「只有 130 字节的 git-lfs 指针」这种最常见的错误，并告诉你该运行哪条 `git lfs pull`；
4. 把 `assets/p3553` 做成指向该目录的符号链接（不复制 3.5 GiB），并把
   `kart-train/webclone/site` 指向 `assets/`。

想复制而不是链接，加 `--copy`。

## 没有 KartSim 仓库时

资源来自游戏发行包。仓库里的下载脚本 `kart-train/webclone/fetch_packs.py` 会从
kartweb.app / GitHub LFS 拉取并逐个校验 sha256。用它下好以后同样执行上面的
`import-resources.sh --mirror <你下好的 webclone/site>`。

## 为什么不在发布包里

见 `docs/OFFLINE_AUDIT.md` 的「资源版权」一节：这些容器是原游戏的资源数据，仓库
README 也写明「只供自己研究和离线运行，不要公开传播」。把训练代码、引擎和依赖
公开是没问题的，把游戏资源重新分发不行。
