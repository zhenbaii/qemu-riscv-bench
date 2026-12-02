RVV integer array benchmark

This suite compares two QEMU revisions running the same RISC-V array program.
It measures complete vector kernels, including loads, stores, loop control and
vector-length setup. It complements application/build benchmarks; its speedups
are not estimates of whole-application speedups or native RISC-V hardware peak
performance. The workload and measurement sources are contained in vector/.

The original benchmark code is MIT-licensed. See LICENSE and PROVENANCE.md at
the repository root for licensing and AI-assisted origins. This benchmark is
not a contribution to upstream QEMU.

Requirements

Use Linux, Bash, Python 3.12+, the Python dependencies in requirements.txt, and
the dependencies needed to build QEMU. Install a RISC-V GCC 14 cross compiler
with RVV 1.0 intrinsics (riscv_vector.h), static RISC-V libc/development files,
and RISC-V binutils including riscv64-linux-gnu-objdump. The default compiler is
riscv64-linux-gnu-gcc-14. These host-side cross-toolchain dependencies must be
installed by the user; the package benchmark's guest-cc1 bootstrap does not
provide them for this suite.

Put a QEMU checkout beside this repository as ../qemu, or set QEMU_SRC to its
path. Both BASELINE_COMMIT and PATCHED_COMMIT must already be available in that
checkout. Obtain the candidate commits or apply and commit the candidate patch
before running; the benchmark does not fetch missing experimental revisions.

Run from the benchmark repository root

  ./reproduce.sh BASELINE_COMMIT PATCHED_COMMIT --recipe rvv-integer

Quick workflow/correctness check:

  ./reproduce.sh BASELINE_COMMIT PATCHED_COMMIT --recipe rvv-integer-smoke

Read-only preview of the full matrix, protocol and timing settings:

  ./reproduce.sh BASELINE_COMMIT PATCHED_COMMIT --recipe rvv-integer --dry-run

The positional arguments are QEMU revisions, not executable paths. Resolvable
short commits are accepted; full commit IDs are recorded. The script verifies
and reuses intact recorded default native/static QEMU builds. When a matching
build is unavailable, a standalone checkout uses scripts/build-qemu.sh to build
the two revisions serially. In a recognized experiment workspace, the script
may instead use its automatically detected build-qemu-experiment.sh wrapper.
Building requires no uncommitted tracked QEMU changes; the scripts do not stash
such changes automatically.

The default affinity is logical CPU2. Add --affinity auto to choose the lowest
allowed logical CPU, or --affinity CPU to select another available single CPU.
The suite requires one logical CPU and rejects multi-CPU masks. Avoid running
other performance workloads concurrently. Affinity does not reserve a core,
disable SMT, fix CPU frequency or disable boost; host conditions are recorded.

Workloads and fixed protocol

All arithmetic uses uint32_t with modulo-2^32 results, SEW32 and LMUL1. Inputs
are initialized from a fixed seed and are immutable; every call overwrites a
separate output array. The six kernels compute, independently for each i:

  macc   : c[i] + a[i] * b[i]
  nmsac  : c[i] - a[i] * b[i]
  madd   : c[i] * a[i] + b[i]
  nmsub  : b[i] - c[i] * a[i]
  horner : y = c[i]; repeat k=0..7: y = y * a[i] + coefficient[k]
  dot8   : c[i] + sum(k=0..7, a[k*N+i] * b[k*N+i])

dot8 produces N outputs; it is not a reduction of the entire array to one
number. Horner's coefficient broadcast may lower to a zero-stride vector load;
that cost remains inside kernel timing. The build checks that each kernel's
expected VV instruction is present in the generated assembly.

protocol.json defines the standard profile and records source SHA256 values:

  N = 4096, 65539, 1048576; VLEN = 128, 256 bits.
  Six kernels x three lengths x two VLEN settings = 36 normal cases.
  Four more cases use macc/madd, both VLEN settings, N=65535 and row length 3.

Each short row is processed independently, without combining adjacent rows.
Its VL is always below VLMAX, providing a partial-vector control. In contrast,
N=65539 has a three-element tail but mostly full-vector iterations. The standard
profile therefore contains 40 cases. Smoke uses N=19 for the six normal kernels
at both VLEN settings plus the four short-row controls: 16 cases total.

Measurement and validation

Each invocation first initializes inputs, calculates an independent scalar
reference, and executes two warmup calls in that same process. It then times
repeated complete kernel calls with CLOCK_MONOTONIC. Initialization, the scalar
reference, warmups, full output comparison, checksum and printing are outside
the timer. Warmup prepares that process's translated code; it does not imply
that every data set fits in cache.

For each case, calibration selects one shared repetition count for both QEMU
versions, targeting about 0.15 seconds on the slower side. Standard measurement
then alternates six AB/BA pairs: 12 samples per case, 480 formal samples total.
Calibration observations are retained separately. Smoke uses a 0.005-second
target and one pair per case: 32 workflow samples. Smoke is not suitable for
performance conclusions.

Every output element is compared with the scalar reference. Both variants must
produce the same checksum. Errors stop the run and preserve failure records.
All successful observations are retained, including slow ones; there is no
automatic outlier removal or requirement that the candidate must be faster.
Each case reports median baseline kernel time / median candidate kernel time;
a ratio above 1 means faster execution by the candidate. Process wall time is
recorded separately. Different cases are not merged into one aggregate score.

Existing QEMU binaries: lower-level entry point

  python3 vector/run.py \
    --baseline BASE/qemu-riscv64 \
    --candidate CANDIDATE/qemu-riscv64 \
    --baseline-commit BASELINE_FULL_COMMIT

Both binaries need matching sibling metadata.json files, as produced by the
build scripts, and identical configure arguments. Their commits and actual
SHA256 values are checked. The lower-level default expected baseline is
fae886567b48c672977acde6b775dd7e2d2121c1; explicitly pass --baseline-commit for
another baseline. The recipe entry point supplies its chosen baseline commit
automatically, so the standard benchmark is not restricted to that revision.

vector/run.py builds a fresh small guest in each result directory, outside the
timer; both QEMU versions run that same executable. It never builds or switches
QEMU. Useful options are --profile smoke, --check-only, --affinity CPU, --cc PATH,
and --output NEW_DIRECTORY. Existing output directories are never overwritten.
The guest is statically linked with -march=rv64gcv. Scalar reference/main code
disable automatic vectorization; vector kernels are compiled separately and
LTO is disabled.

Results and retained evidence

Recipe runs: data/vector-kernels/UTC_TIMESTAMP/
Direct vector/run.py runs: vector/runs/UTC_TIMESTAMP/

Each run retains:
  workflow.json             status, protocol, QEMU/toolchain identities, commands
  build.log and run.log      build and measurement logs
  workload/                 source snapshot, guest, assembly and build manifest
  harness/                  runner, summarizer, protocol and documentation snapshot
  opcode-audit.json          expected VV instruction checks
  measurement/metadata.json  parameters, host conditions and file hashes
  measurement/results.json  calibration and formal observations, completion status
  measurement/raw-samples.jsonl  exact commands, output and raw timing records
  measurement/summary.txt   readable per-case results and standard/smoke label
  measurement/summary.json, summary.csv, samples.csv  machine-readable statistics

Recipe runs also retain the shared harness manifest and adapter source snapshot.
bench-source-snapshot/recipe.yml is the canonical recipe for the selected
profile; it does not claim to record a future custom include chain. Source and
binary hashes match the retained build record, but do not independently prove
a hermetic/reproducible toolchain environment. Compare protocol, guest binary,
QEMU revisions and host conditions before comparing results across runs.

Known limits and changes

The initial candidate measurements for small nmsac arrays had two separated
timing clusters, including after longer measurements. Their cause remains
unlocalized. Keep both clusters; a median between them is not a stable typical
per-invocation slowdown. This is one reason to retain all raw observations.

This suite covers six integer kernels, not all RVV applications or all element
sizes. The fixed recipe uses protocol.json unchanged. Low-level run-bench.py
parameter overrides are labeled custom-diagnostic. Update the protocol and
source hashes when changing the workload, and retain old snapshots/results.
