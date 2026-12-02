#!/usr/bin/env bash
set -euo pipefail
here=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
cc=${RISCV_CROSS_CC:-riscv64-linux-gnu-gcc-14}
common=(-g0 -march=rv64gcv -mabi=lp64d -fno-lto -Wall -Wextra)
variants=$(python3 - "${here}/variants.def" <<'PY'
import re
import sys
from pathlib import Path
for line in Path(sys.argv[1]).read_text().splitlines():
    match = re.fullmatch(r'V\((8|16|32|64), (mf4|mf2|m1|m2|m4|m8), (ta|tu)\)', line)
    if not match:
        sys.exit(f'Invalid variant definition: {line!r}')
    print(*match.groups())
PY
)
objects=()
while read -r sew lmul tail; do
    object="${here}/kernels-e${sew}-${lmul}-${tail}.o"
    tu=0
    if [[ $tail == tu ]]; then tu=1; fi
    "${cc}" "${common[@]}" -O3 -DBENCH_SEW="${sew}" -DBENCH_LMUL="${lmul}" \
        -DBENCH_TAIL="${tail}" -DBENCH_TU="${tu}" \
        -c "${here}/kernels.c" -o "${object}"
    objects+=("${object}")
done <<< "${variants}"
for name in main scalar; do
    "${cc}" "${common[@]}" -O2 -fno-tree-vectorize -fno-tree-slp-vectorize \
        -c "${here}/${name}.c" -o "${here}/${name}.o"
done
"${cc}" "${common[@]}" -static "${here}/main.o" "${here}/scalar.o" \
    "${objects[@]}" -o "${here}/bench"
"${cc}" --version > "${here}/compiler-version.txt"
riscv64-linux-gnu-objdump -d "${here}/bench" > "${here}/bench.disassembly"
sha256sum "${here}/bench" > "${here}/bench.sha256"
