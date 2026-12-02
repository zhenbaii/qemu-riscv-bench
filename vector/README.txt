RVV integer array benchmark

This suite compares two QEMU revisions running the same RISC-V array program.
It measures complete vector kernels, including loads, stores, loop control and
vector-length setup. It complements application/build benchmarks; its speedups
are not estimates of whole-application speedups or native RISC-V hardware peak
performance. The workload and measurement sources are contained in vector/.

The original benchmark code is MIT-licensed. See LICENSE and PROVENANCE.md at
the repository root for licensing and source history.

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

Arithmetic uses uint8_t/uint16_t/uint32_t/uint64_t with modulo-2^SEW results.
Inputs combine unsigned boundary values and fixed-seed random values and are
immutable; every call overwrites a separate output array. The independent
scalar oracle uses unsigned intermediates, including for narrow products.
The six kernels compute, independently for each i:

  macc   : c[i] + a[i] * b[i]
  nmsac  : c[i] - a[i] * b[i]
  madd   : c[i] * a[i] + b[i]
  nmsub  : b[i] - c[i] * a[i]
  horner : y = c[i]; repeat k=0..7: y = y * a[i] + coefficient[k]
  dot8   : c[i] + sum(k=0..7, a[k*N+i] * b[k*N+i])

dot8 produces N outputs; it is not a reduction of the entire array to one
number. Horner's coefficient broadcast may lower to a zero-stride vector load;
that cost remains inside kernel timing. The build checks all 156 compiled
kernel functions for the expected VV instruction and SEW/LMUL/tail setting
in the generated assembly.

protocol.json defines the standard profile and records source SHA256 values:

  VLEN = 128, 256 bits; 26 variants listed in variants.def and protocol.json.
  All four SEWs use m1/m2/m4/m8 with ta.
  SEW8/16 also use mf2/mf4 with both ta and tu; SEW32 uses mf2 with both.
  ELEN64 does not support SEW32/mf4 or SEW64/fractional LMUL.

  36 normal cases: six kernels, SEW32/m1/ta, N=4096/65539/1048576, both VLENs.
  200 configuration cases: four VV operations, the other 25 variants,
      N=65539, both VLENs.
  208 shortrows cases: all four VV operations, all 26 variants, both VLENs,
      N=65535 and row length min(3, VLMAX-1).

Each short row is processed independently, without combining adjacent rows;
its VL is strictly below VLMAX even for SEW64 and fractional LMUL. Standard
contains 444 cases. Smoke uses N=19 for the 12 normal and 208 shortrows cases,
and N=2*VLMAX+3 for the 200 configuration cases: 420 small cases total. The
configuration smoke cases include full vectors as well as a partial final
vector, including for large LMUL. Shortrows alone would miss the full-VL path.

These are separate dimensions, not a single aggregate score. The configuration
sweep holds element count fixed, so its working-set bytes vary with SEW.
Comparing baseline/candidate within a case keeps the same data and dimensions.
Changing the sources/protocol creates a new measurement identity; historical
SEW32-only results and retained source snapshots are not rewritten or reused.

Measurement and validation

Each invocation first initializes inputs, calculates an independent scalar
reference, and executes two warmup calls in that same process. It then times
repeated complete kernel calls with CLOCK_MONOTONIC. Initialization, the scalar
reference, warmups, full output comparison, checksum and printing are outside
the timer. Warmup prepares that process's translated code; it does not imply
that every data set fits in cache.

For each case, calibration selects one shared repetition count for both QEMU
versions, targeting about 0.15 seconds on the slower side. Standard measurement
then alternates six AB/BA pairs: 12 samples per case, 5328 formal samples total.
Calibration observations are retained separately. Smoke uses a 0.005-second
target and one pair per case: 840 workflow samples. Smoke is not suitable for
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

Checking actual helper execution

SEW alone does not identify the host execution path. In the current x86 QEMU
backend, mul_vec/MO_8 returning -1 requests expansion into other SIMD operations,
and V64 is enabled by AVX1. SEW64 SIMD multiplication needs AVX512DQ/VL/F.
Fractional LMUL with ta fails the RISC-V fast-path gate; an operation smaller
than eight bytes also fails that gate, including VLEN128/mf4 with tu.

On the current x86 backend, VLEN256/m8 produces a 256-byte operation. gvec's
four-chunk inline limit with a maximum 32-byte host vector is 128 bytes, so
these cases naturally execute the new compact helpers, at all four SEWs.
They are already included in the configuration performance sweep.

To verify actual execution independently, use the retained guest from a run:

  python3 vector/check-helpers.py \
    --qemu CANDIDATE/qemu-riscv64 \
    --guest RESULT_DIRECTORY/workload/bench \
    --output NEW_HELPER_DIAGNOSTIC_DIRECTORY

This requires native GDB, permission to trace its child, and a candidate binary
with the new helper symbols. It checks 16 native m8/VLEN256 cases, requires an
actual breakpoint hit for each expected helper, and then completes the guest's
scalar comparison. Commands, logs, checksums and binary identities are retained.
It changes no host CPU feature bits. Debugger executions are separate from
the performance samples; they cannot supply performance measurements. A missing
helper hit fails the check, rather than being inferred from guest parameters.

Known limits and changes

The initial candidate measurements for small nmsac arrays had two separated
timing clusters, including after longer measurements. Their cause remains
unlocalized. Keep both clusters; a median between them is not a stable typical
per-invocation slowdown. This is one reason to retain all raw observations.

This suite covers six integer kernels and the listed legal configurations, not
all RVV instructions or masked/tail-register architectural conformance. The
fixed recipe uses protocol.json unchanged. Low-level run-bench.py
parameter overrides are labeled custom-diagnostic. Update the protocol and
source hashes when changing the workload, and retain old snapshots/results.
