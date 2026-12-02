# QEMU RISC-V benchmark

[English](README.md)

## 复现补丁结果

需要 Linux、Python 3.12+、QEMU 构建依赖和 RISC-V Linux 交叉工具链。
采样需要宿主机的 `perf`。

通用负载使用 `build.compiler: rvv` 时，bench 会在首次计时前下载 GCC，
构建并缓存 guest `cc1`。宿主机需要 RISC-V GCC 14.2.0 交叉编译器、
`gcc`、`g++`、`make` 和 `dpkg-deb`。

准备一份干净的 QEMU checkout，确保基线和补丁两个 commit 都在其中。
将它放在 bench 仓库旁的 `../qemu`，也可以用 `QEMU_SRC` 指定路径。
以下命令在 bench 仓库根目录运行。

```sh
python3 -m venv .venv
. .venv/bin/activate
python3 -m pip install -r requirements.txt

./reproduce.sh BASELINE_COMMIT PATCHED_COMMIT --recipe recipe-name
```

把 `recipe-name` 换成 [`recipes/`](recipes/) 下去掉 `.yml` 后缀的文件名。
脚本会核验并复用已有默认 native/static 构建，缺少时串行构建两份 QEMU，
然后运行所选 recipe。需要构建时源码树必须干净；已有匹配构建时无需切换源码。
加 `--dry-run` 可预览，
用 `--affinity CPU` 可覆盖 recipe 的绑核设置。

向量数组计算也使用同一个入口：

```sh
./reproduce.sh BASELINE_COMMIT PATCHED_COMMIT --recipe rvv-integer
./reproduce.sh BASELINE_COMMIT PATCHED_COMMIT --recipe rvv-integer-smoke
```

`rvv-integer` 保留六个整数数组内核的三档长度测试，并增加四条 VV 指令的
SEW8/16/32/64、m1/m2/m4/m8、合法 mf2/mf4 的 ta/tu 和对称短行对照。
两种 VLEN 下共 444 组；`rvv-integer-smoke` 使用 420 组小规模输入检查流程和
正确性，不用于性能结论。短行长度随 VLMAX 调整，保证每条指令都走部分向量。
向量流程使用单个逻辑 CPU，每次保存独立的源码、负载、版本与原始样本。
具体计时范围和限制见 [向量流程说明](vector/README.txt)。
负载 C 源码、独立标量校验和构建/测量脚本均包含在仓库的 [`vector/`](vector/) 中。
需要安装支持 RVV intrinsics 的 RISC-V GCC14 交叉工具链、RISC-V Linux 静态 libc
以及 `riscv64-linux-gnu-objdump`；这套负载不使用通用构建测试的 guest 编译器下载流程。
基线和补丁两个 QEMU 提交都需要已经存在于选定的 QEMU checkout 中。

## 使用已有的 QEMU 二进制

```sh
./run.sh --list

./run.sh --config experiments/packages.example.yml zlib \
  --qemu baseline=/path/to/baseline/qemu-riscv64 \
  --qemu candidate=/path/to/patched/qemu-riscv64
```

运行 guest 程序时，用同一组 `--qemu` 参数运行
`./run.sh --config experiments/programs.example.yml`。
自定义负载和 recipe 见 [YAML 配置说明](docs/configuration.md)。

Recipe 会在终端汇总结果。报告和原始样本保存在 `data/`。

[测量流程](docs/protocol.md) · [来源说明](PROVENANCE.md)
