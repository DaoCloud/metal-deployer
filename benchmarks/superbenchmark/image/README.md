
# Superbenchmark CLI 镜像

该目录新增了一个用于构建 `Superbenchmark CLI` 工具镜像的 Dockerfile，目标是提供一个可直接运行 `sb` 命令的轻量镜像，便于在控制节点或运维节点上执行 Superbenchmark 相关任务。

## 镜像内容

当前镜像定义位于 `image/Dockerfile`，基于 `python:3.11-slim` 构建（可用构建参数 `BASE_IMAGE` 替换），同时提供 `linux/amd64` 和 `linux/arm64`（GB300 / Grace），主要包含以下内容：

- **Superbenchmark 源码**
  - 构建时从 `https://github.com/microsoft/superbenchmark` 拉取源码。
  - 默认使用 `v0.12.0` 标签，可通过构建参数覆盖。

- **Python 运行环境**
  - 基于 Python 3.11。
  - 通过 `python -m pip install .` 安装 Superbenchmark CLI。

- **系统工具**
  - `ca-certificates`
  - `git`
  - `openssh-client`
  - `rsync`
  - `sshpass`
  - `vim-tiny`

- **SSH 默认配置**
  - 镜像内写入 `/etc/ssh/ssh_config`。
  - 默认关闭严格主机校验，避免批量执行时因 host key 交互导致失败。

## 功能说明

该镜像主要用于提供一个开箱即用的 `sb` 命令执行环境，适合以下场景：

- **作为控制节点 CLI 镜像**
  - 在容器中直接运行 `sb version`、`sb deploy`、`sb run` 等命令。

- **用于远程批量执行**
  - 镜像内已包含 SSH 客户端、`rsync`、`sshpass` 等工具，便于配合 inventory 或自动化流程下发任务。

- **用于集群环境基线测试与性能测试编排**
  - 适合作为 Superbenchmark 控制端容器，而不是节点侧的业务运行镜像。

## Patch 说明

当前镜像在构建过程中按顺序应用两个补丁：`image/patches/control-node-use-inventory-hosts.patch`、`image/patches/container-cli.patch`。

第一个补丁主要包含两类修复：

- **兼容新版 pandas**
  - 修复 `result_summary.py` 中 `DataFrame.drop()` 的调用方式，避免新版 pandas 对 `columns=` 和 `axis=` 混用时报错。
  - 修复 `to_excel()` 调用方式，改为显式使用 `sheet_name=` 等关键字参数，以兼容新版 pandas 的关键字参数约束。

- **控制节点使用 inventory 主机名/地址**
  - 修改 `check_env.yaml` 中节点列表来源，从 `ansible_hostname` 改为直接使用 inventory 中的主机条目。
  - `NODE_RANK` 的计算也从 `ansible_hostname` 切换为 `inventory_hostname`。
  - 这样做的目的是让 MPI/远程执行使用与 Ansible inventory 一致的可达地址，避免节点之间无法解析 `ansible_hostname` 时导致失败。

第二个补丁让 worker 节点上的容器 CLI 可配置：

- **节点只有 containerd、没有 Docker 时使用 nerdctl**
  - `sb` 读取环境变量 `SB_CONTAINER_CLI`（默认 `docker`），例如 `nerdctl --namespace testkit`；`deploy.yaml`、`check_env.yaml` 和 `sb run` 中原本写死的 `docker` 命令都改用它。
  - 非 docker 时不挂载 `/var/run/docker.sock`，并用 `run -td` 代替 `run -itd`（nerdctl 不支持 `-i` 与 `-d` 同时使用）。
  - 未设置时行为与原版一致。testkit 的 `runtime.container_cli: nerdctl` 依赖这个补丁。

## 构建说明

在 `superbenchmark` 目录下执行：

```bash
docker build -t superbenchmark-cli:latest -f image/Dockerfile image
```

## 可选构建参数

可以通过如下参数覆盖上游仓库地址和版本：

```bash
docker build \
  -t superbenchmark-cli:latest \
  -f image/Dockerfile image \
  --build-arg SUPERBENCH_REPO_URL=https://github.com/microsoft/superbenchmark \
  --build-arg SUPERBENCH_TAG=v0.12.0
```

Docker Hub 不通时可替换基础镜像：

```bash
--build-arg BASE_IMAGE=docker.m.daocloud.io/library/python:3.11-slim
```

## 构建 arm64 镜像

在仓库根目录执行（非 arm64 主机需已注册 QEMU binfmt，pip 安装在模拟下约 30–40 分钟）：

```bash
make build-sbcli-arm64
# 或
docker buildx build --platform linux/arm64 --load -t sbcli:arm64 benchmarks/superbenchmark/image
```

CI（`.github/workflows/call-build-image.yaml`）会同时构建 amd64 与 arm64 并推送为同一个多架构 tag。

> 说明：sbcli 内的 `sb` CLI 为 v0.12.0。GB300 被测节点使用 SuperBench main 分支镜像（`docker.io/superbench/main:cuda13.0`）和 `config_gb300_*.yaml` 配置，见 `../README.md`。

## 构建结果验证

Dockerfile 中已经在构建阶段执行：

```bash
sb version
```

用于验证 CLI 安装是否成功。

镜像构建完成后，也可以手动验证：

```bash
docker run --rm superbenchmark-cli:latest sb version
```

## 运行方式说明

该镜像默认入口为：

```bash
sleep infinity
```

因此可以作为常驻工具容器使用，例如：

```bash
docker run -it --rm superbenchmark-cli:latest
```

或者覆盖入口直接执行命令：

```bash
docker run --rm --entrypoint sb superbenchmark-cli:latest version
```

## 目录结构

```text
superbenchmark/
├── README.md
└── image/
    ├── Dockerfile
    └── patches/
        ├── control-node-use-inventory-hosts.patch
        └── container-cli.patch
```