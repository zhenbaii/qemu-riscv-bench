# Provenance

The harness is assembled from the independently developed benchmark scripts in
the QEMU experiment workspace, with AI-assisted development and adaptation.
The package runner and `vsetivli` loop originated in the experiments of
2026-11-03/04. The eight `vsetvli` fixtures and host-GDB counter originated in
the local reviewer-followup experiment of 2026-11-06. The standalone entry
points, portability changes, documentation, and additional checks were prepared
on 2026-11-07.

`results/20261106-vsetvli-v1-v2/` contains a documented export of historical
measurements. Machine-local paths were omitted from exported sample rows;
times, iteration counts, sample order, hashes, and revision identities were
preserved. Original source-file SHA-256 values are recorded in the export.
Reorganizing the harness does not turn these into fresh measurements.

The benchmark infrastructure and original fixtures are offered under the MIT
license in `LICENSE`. Downloaded GCC, Debian packages, LZ4, zlib, SQLite, and
zlib-ng remain separate upstream works under their respective licenses. Their
source URLs, fixed release versions, and checksums are recorded by the harness.
The optional counter plugin uses the public `qemu-plugin.h` API supplied by the
user's QEMU build.

The recorded QEMU v2 revision is an AI-assisted local research implementation,
not an upstream contribution or an upstream commit. This repository's results
do not attest to upstream acceptance or a developer certificate of origin for
that implementation.

The integer RVV array suite in `vector/` was prepared on 2026-12-02 with
AI-assisted development. Its six kernels, scalar reference, build script and
measurement harness are original benchmark code under this repository's MIT
license. No implementation from STREAM, PolyBench or RiVEC was copied; those
projects informed the measurement design only. The complete source is included
so a checkout does not depend on a private experiment workspace or prebuilt
guest program. This is independently published research infrastructure, not a
contribution to the QEMU source tree. Benchmark timings do not certify the
provenance or upstream eligibility of the QEMU patches being measured.
