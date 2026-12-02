#!/usr/bin/env bash
set -euo pipefail
here=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
cc=${RISCV_CROSS_CC:-riscv64-linux-gnu-gcc-14}
common=(-g0 -march=rv64gcv -mabi=lp64d -fno-lto -Wall -Wextra)
"${cc}" "${common[@]}" -O3 -c "${here}/kernels.c" -o "${here}/kernels.o"
for name in main scalar; do
    "${cc}" "${common[@]}" -O2 -fno-tree-vectorize -fno-tree-slp-vectorize \
        -c "${here}/${name}.c" -o "${here}/${name}.o"
done
"${cc}" "${common[@]}" -static "${here}/main.o" "${here}/scalar.o" \
    "${here}/kernels.o" -o "${here}/bench"
"${cc}" --version > "${here}/compiler-version.txt"
riscv64-linux-gnu-objdump -d "${here}/bench" > "${here}/bench.disassembly"
sha256sum "${here}/bench" > "${here}/bench.sha256"
