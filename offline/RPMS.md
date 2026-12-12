# 系统 RPM：这个包不需要额外装任何软件

结论来自实际构建与 `ldd`：

```
$ ldd bin/kart-native-env
    linux-vdso.so.1
    libstdc++.so.6 => /lib64/libstdc++.so.6
    libm.so.6      => /lib64/libm.so.6
    libgcc_s.so.1  => /lib64/libgcc_s.so.1
    libc.so.6      => /lib64/libc.so.6
    /lib64/ld-linux-x86-64.so.2
```

这五个动态库由 Fedora 的基本系统提供（软件包 `glibc`、`libstdc++`、`libgcc`），
任何 Fedora Workstation 安装都有，因此 `offline/system-rpms/` 是空的，安装器不会
擅自安装、替换或降级系统软件包。

包里的其它运行时自带全部依赖，不依赖系统组件：

| 组件 | 依赖来源 |
|---|---|
| Python 3.11 | `offline/python/`（python-build-standalone，自带 libc 之外的运行库） |
| PyTorch / numpy | `offline/python-wheels/`（manylinux wheel） |
| Node.js 22 | `offline/node/`（官方 linux-x64 发行包） |
| CUDA | 在 torch 的 `nvidia-*` wheel 里，不装系统 CUDA Toolkit |
| NVIDIA 驱动 | **由用户机器提供**，不在包内，安装器从不升级它 |

## 如果 `ldd` 真的报了缺库

```bash
ldd bin/kart-native-env | grep 'not found'
dnf provides '*/libfoo.so.1'        # 找出提供它的软件包
sudo dnf install <包名>             # 由你自己决定装不装
```

`./scripts/doctor.sh` 会把缺的库名列出来，并提示用 `dnf provides` 查来源；
安装器不会自动联网安装。

## 为什么没有把运行库放进 `bin/runtime-libraries/`

`kart-native-env` 只用到 glibc、libstdc++、libgcc 和 libm，而这几样是系统核心
组件。把它们复制进应用目录再用 `LD_LIBRARY_PATH` 覆盖，会和系统其它程序用不同
版本的 C++ 运行时，是崩溃和安全更新的常见来源。所以这里选择用系统自带的版本，
并用 `manifests/runtime-manifest.json` 记录具体的符号版本要求。
