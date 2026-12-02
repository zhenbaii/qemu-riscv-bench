#!/usr/bin/env python3
"""Paired QEMU measurements of verified, in-memory RVV integer kernels."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
KERNELS = ("macc", "nmsac", "madd", "nmsub", "horner", "dot8")
BASELINE = "fae886567b48c672977acde6b775dd7e2d2121c1"
PROFILE_FIELDS = {"pairs", "target_seconds", "warmups", "kernels", "sizes",
                  "vlens", "stages", "no_short_rows"}


def sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def save_json(path: Path, value: object) -> None:
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, indent=2) + "\n")
    temporary.replace(path)


def file_info(path: Path) -> dict:
    path = path.resolve()
    return {"path": str(path), "sha256": sha256(path), "bytes": path.stat().st_size}


def qemu_info(path: Path) -> dict:
    info = file_info(path)
    metadata = json.loads((Path(info["path"]).parent / "metadata.json").read_text())
    if metadata.get("sha256") != info["sha256"]:
        raise RuntimeError(f"QEMU binary/metadata mismatch: {path}")
    info["build_metadata"] = metadata
    info["commit"] = metadata["commit"]
    return info


def guest_manifest_info(path: Path, guest: dict) -> dict:
    """Match a local build record to files, without claiming reverse verification."""
    info = file_info(path)
    manifest = json.loads(path.read_text())
    if manifest.get("schema") != 1 or manifest.get("guest", {}).get("sha256") != guest["sha256"]:
        raise RuntimeError("Guest build manifest does not match the guest binary")
    sources = manifest.get("sources")
    required = {"main.c", "scalar.c", "kernels.c", "kernels.h", "build.sh", "SOURCE.txt"}
    if not isinstance(sources, dict) or set(sources) != required:
        raise RuntimeError("Guest build manifest has incomplete or unexpected source names")
    for name, expected in sources.items():
        if sha256(path.parent / name) != expected:
            raise RuntimeError(f"Guest build source differs from manifest: {name}")
    return {**info, "content": manifest}


def snapshot_sources(out: Path, protocol: Path, guest_directory: Path) -> list[dict]:
    """Retain the exact local harness sources used for this run."""
    destination = out / "source-snapshot"
    destination.mkdir()
    names = {"run-bench.py": HERE / "run-bench.py",
             "summarize.py": HERE / "summarize.py"}
    for name in ["main.c", "scalar.c", "kernels.c", "kernels.h", "build.sh"]:
        names[name] = guest_directory / name if (guest_directory / name).is_file() else HERE / name
    if (guest_directory / "SOURCE.txt").is_file():
        names["SOURCE.txt"] = guest_directory / "SOURCE.txt"
    for name in ["run.py", "run.sh", "build.py", "SOURCE.txt"]:
        if (HERE / name).is_file():
            names.setdefault(name, HERE / name)
    entries = []
    for name, source in sorted(names.items()):
        target = destination / name
        shutil.copyfile(source, target)
        info = file_info(source)
        if sha256(target) != info["sha256"]:
            raise RuntimeError(f"Source changed while snapshotting: {source}")
        entries.append({**info, "snapshot": str(target.relative_to(out))})
    target = destination / "protocol.json"
    shutil.copyfile(protocol, target)
    info = file_info(protocol)
    if sha256(target) != info["sha256"]:
        raise RuntimeError("Protocol changed while snapshotting")
    entries.append({**info, "snapshot": str(target.relative_to(out))})
    return entries


def host_snapshot(cpu: int) -> dict:
    def read(path):
        try:
            return Path(path).read_text().strip()
        except OSError:
            return None
    base = Path(f"/sys/devices/system/cpu/cpu{cpu}")
    names = ("topology/thread_siblings_list", "cpufreq/scaling_governor",
             "cpufreq/scaling_cur_freq", "cpufreq/scaling_min_freq",
             "cpufreq/scaling_max_freq", "cpufreq/energy_performance_preference")
    return {"utc": datetime.now(timezone.utc).isoformat(),
            "uname": platform.uname()._asdict(),
            "affinity": sorted(os.sched_getaffinity(0)),
            "cpu_settings": {name: read(base / name) for name in names},
            "boost": read("/sys/devices/system/cpu/cpufreq/boost"),
            "loadavg": read("/proc/loadavg"),
            "memory_pressure": read("/proc/pressure/memory")}


def make_cases(args) -> list[dict]:
    cases = []
    for kernel in args.kernels:
        for n in args.sizes:
            for vlen in args.vlens:
                cases.append({"group": "normal", "kernel": kernel, "n": n,
                              "stages": args.stages, "row_length": n, "vlen": vlen})
    if not args.no_short_rows:
        for kernel in ("macc", "madd"):
            if kernel in args.kernels:
                for vlen in args.vlens:
                    cases.append({"group": "shortrows", "kernel": kernel, "n": 65535,
                                  "stages": args.stages, "row_length": 3, "vlen": vlen})
    for case in cases:
        case["id"] = (f"{case['group']}-{case['kernel']}-n{case['n']}-"
                      f"s{case['stages']}-r{case['row_length']}-v{case['vlen']}")
        case["arithmetic_ops_per_element"] = (
            2 * case["stages"] if case["kernel"] in {"horner", "dot8"} else 2)
    return cases


def arguments():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", type=Path, required=True)
    parser.add_argument("--candidate", type=Path, required=True)
    parser.add_argument("--baseline-commit", default=BASELINE,
                        help="Expected full baseline revision; explicitly change for a new experiment")
    parser.add_argument("--protocol", type=Path, default=HERE / "protocol.json")
    parser.add_argument("--profile", choices=["standard", "smoke"], default="standard")
    parser.add_argument("--guest", type=Path, default=HERE / "bench")
    parser.add_argument("--guest-build-manifest", type=Path,
                        help="Optional retained guest build metadata from the fixed workflow")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--pairs", type=int)
    parser.add_argument("--target-seconds", type=float)
    parser.add_argument("--warmups", type=int)
    parser.add_argument("--affinity", type=int, default=2)
    parser.add_argument("--timeout", type=float, default=180)
    parser.add_argument("--calibration-rounds", type=int, default=6)
    parser.add_argument("--max-repetitions", type=int, default=10000000)
    parser.add_argument("--kernels", nargs="+", choices=KERNELS)
    parser.add_argument("--sizes", nargs="+", type=int)
    parser.add_argument("--vlens", nargs="+", type=int, choices=[128, 256])
    parser.add_argument("--stages", type=int)
    parser.add_argument("--no-short-rows", action="store_true", default=None)
    args = parser.parse_args()
    try:
        protocol = json.loads(args.protocol.read_text())
        if not isinstance(protocol.get("version"), str) or not protocol["version"]:
            raise ValueError("protocol requires a nonempty version string")
        settings = protocol["profiles"][args.profile]
        if not isinstance(settings, dict) or set(settings) != PROFILE_FIELDS:
            raise ValueError(f"profile fields must be exactly {sorted(PROFILE_FIELDS)}")
        for key, value in settings.items():
            if getattr(args, key) is None:
                setattr(args, key, value)
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.error(f"Invalid protocol: {error}")
    for key in ["pairs", "warmups", "stages"]:
        if type(getattr(args, key)) is not int:
            parser.error(f"{key} must be an integer")
    for key in ["sizes", "vlens", "kernels"]:
        if not isinstance(getattr(args, key), list) or not getattr(args, key):
            parser.error(f"{key} must be a nonempty list")
    if (any(type(n) is not int for n in args.sizes + args.vlens) or
            any(v not in [128, 256] for v in args.vlens) or
            any(k not in KERNELS for k in args.kernels)):
        parser.error("Invalid kernel, size, or VLEN in protocol")
    if type(args.no_short_rows) is not bool:
        parser.error("no_short_rows must be boolean")
    if not isinstance(args.target_seconds, (int, float)) or isinstance(args.target_seconds, bool):
        parser.error("target_seconds must be numeric")
    if not re.fullmatch(r"[0-9a-fA-F]{40}", args.baseline_commit):
        parser.error("--baseline-commit must be a full 40-digit hexadecimal commit ID")
    args.baseline_commit = args.baseline_commit.lower()
    if min(args.pairs, args.stages, args.calibration_rounds, args.max_repetitions, *args.sizes) < 1:
        parser.error("counts and sizes must be positive")
    if args.warmups < 1:
        parser.error("at least one in-process warmup is required")
    if not all(math.isfinite(x) and x > 0 for x in [args.target_seconds, args.timeout]):
        parser.error("target-seconds and timeout must be positive and finite")
    if "dot8" in args.kernels and args.stages != 8:
        parser.error("dot8 has exactly eight taps; use --stages 8 when it is selected")
    if any(len(values) != len(set(values)) for values in [args.kernels, args.sizes, args.vlens]):
        parser.error("duplicate kernels/sizes/vlens are not allowed")
    if args.affinity not in os.sched_getaffinity(0):
        parser.error(f"CPU {args.affinity} is not in the allowed affinity set")
    return args, protocol, settings


def main() -> int:
    args, protocol, profile_settings = arguments()
    qemus = {"baseline": qemu_info(args.baseline), "candidate": qemu_info(args.candidate)}
    if qemus["baseline"]["commit"] != args.baseline_commit:
        raise RuntimeError(f"Baseline metadata revision differs from expected {args.baseline_commit}")
    if (qemus["baseline"]["build_metadata"]["configure_args"] !=
            qemus["candidate"]["build_metadata"]["configure_args"]):
        raise RuntimeError("Baseline and candidate build configurations differ")
    guest = file_info(args.guest)
    build_manifest = guest_manifest_info(args.guest_build_manifest.resolve(), guest) \
        if args.guest_build_manifest else None
    if build_manifest and build_manifest["content"]["sources"] != protocol.get("workload_sources_sha256"):
        raise RuntimeError("Guest build sources differ from the fixed workload protocol")
    for info in [guest, *qemus.values()]:
        if not os.access(info["path"], os.X_OK):
            raise RuntimeError(f"Not executable: {info['path']}")
    out = args.output or HERE / "runs" / datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ")
    out = out.resolve()
    lock = (HERE / ".run-bench.lock").open("a")
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    out.mkdir(parents=True, exist_ok=False)
    guest_sources_directory = Path(build_manifest["path"]).parent if build_manifest \
        else Path(guest["path"]).parent
    sources = snapshot_sources(out, args.protocol, guest_sources_directory)
    if build_manifest:
        snapshot_hashes = {Path(entry["snapshot"]).name: entry["sha256"] for entry in sources}
        if any(snapshot_hashes.get(name) != expected
               for name, expected in build_manifest["content"]["sources"].items()):
            raise RuntimeError("Snapshotted guest sources differ from the build manifest")
    protocol_info = file_info(args.protocol)
    frozen_protocol = json.loads((out / "source-snapshot/protocol.json").read_text())
    if frozen_protocol != protocol:
        raise RuntimeError("Protocol changed between argument parsing and snapshot")
    os.sched_setaffinity(0, {args.affinity})
    env = {k: v for k, v in os.environ.items() if not k.startswith("QEMU_")}
    env.update(LC_ALL="C", TZ="UTC")
    cases = make_cases(args)
    metadata = {"qemu": qemus, "guest": guest,
                "protocol": {**protocol_info, "version": protocol["version"], "content": protocol},
                "profile": args.profile,
                "profile_matches_protocol": all(getattr(args, key) == value
                                                for key, value in profile_settings.items()),
                "measurement_class": "diagnostic" if args.profile == "smoke" else "benchmark",
                "source_binary_correspondence": "manifest-matched" if build_manifest else "unverified",
                "source_binary_correspondence_note": "A manifest match checks the recorded build inputs and binary hashes; it is not reverse verification of the binary.",
                "source_snapshot": sources,
                "arguments": {k: str(v) if isinstance(v, Path) else v for k, v in vars(args).items()},
                "runner": file_info(Path(__file__)), "summarizer": file_info(HERE / "summarize.py"),
                "guest_sources": [entry for entry in sources
                                  if Path(entry["path"]).suffix in {".c", ".S", ".h"}],
                "host_before": host_snapshot(args.affinity),
                "timing_scope": "guest total_ns excludes initialization, warmups, reference, verification; wall includes the entire process",
                "element_type": "uint32_t", "lmul": "m1", "sample_policy": "all successful samples retained; no outlier deletion"}
    if not metadata["profile_matches_protocol"]:
        metadata["measurement_class"] = "custom-diagnostic"
    if build_manifest:
        manifest_target = out / "guest-build-manifest.json"
        shutil.copyfile(args.guest_build_manifest, manifest_target)
        if sha256(manifest_target) != build_manifest["sha256"]:
            raise RuntimeError("Guest build manifest changed while snapshotting")
        metadata["guest_build_manifest"] = {
            **build_manifest,
            "snapshot": manifest_target.name,
        }
    result = {"schema": 1, "status": "running", "metadata": metadata, "cases": cases,
              "calibrations": [], "calibration_samples": [], "samples": []}
    save_json(out / "metadata.json", metadata)
    save_json(out / "results.json", result)
    print(f"Results: {out}", flush=True)
    checksums = {}

    def run_one(case, variant, repetitions, phase, pair, order_position):
        command = [qemus[variant]["path"], "-cpu",
                   f"rv64,v=true,vlen={case['vlen']},elen=64", guest["path"],
                   case["kernel"], str(case["n"]), str(case["stages"]),
                   str(case["row_length"]), str(repetitions), str(args.warmups)]
        row = {"case_id": case["id"], "phase": phase, "variant": variant,
               "pair": pair, "order_position": order_position, "repetitions": repetitions,
               "command": command, "started_utc": datetime.now(timezone.utc).isoformat(),
               "qemu_sha256": qemus[variant]["sha256"], "guest_sha256": guest["sha256"],
               "input": {k: case[k] for k in ["kernel", "n", "stages", "row_length", "vlen"]},
               "warmups": args.warmups, "status": "running"}
        start = time.perf_counter_ns()
        try:
            process = subprocess.run(command, env=env, capture_output=True, text=True, timeout=args.timeout)
            row.update(wall_ns=time.perf_counter_ns() - start, returncode=process.returncode,
                       stdout=process.stdout, stderr=process.stderr)
            if process.returncode != 0:
                raise RuntimeError(f"Guest failed ({process.returncode}): {case['id']} / {variant}")
            lines = [line for line in process.stdout.splitlines() if line.strip()]
            if len(lines) != 1:
                raise RuntimeError(f"Expected exactly one JSON output line: {case['id']}")
            payload = json.loads(lines[0])
            row["guest_result"] = payload
            expected = {"kernel": case["kernel"], "n": case["n"], "stages": case["stages"],
                        "row_length": case["row_length"], "repetitions": repetitions,
                        "warmups": args.warmups, "vlenb": case["vlen"] // 8}
            if any(payload.get(k) != v or type(payload.get(k)) is not type(v) for k, v in expected.items()):
                raise RuntimeError(f"Guest input echo mismatch: {case['id']} / {variant}")
            if payload.get("verified") is not True:
                raise RuntimeError(f"Guest verification did not pass: {case['id']} / {variant}")
            total_ns = payload.get("total_ns")
            if type(total_ns) is not int or total_ns <= 0 or "checksum" not in payload:
                raise RuntimeError(f"Invalid guest timing/checksum: {case['id']} / {variant}")
            checksum = json.dumps(payload["checksum"], sort_keys=True)
            if payload["checksum"] is None or checksums.setdefault(case["id"], checksum) != checksum:
                raise RuntimeError(f"Output checksum mismatch: {case['id']} / {variant}")
            elements = case["n"] * repetitions
            operations = elements * case["arithmetic_ops_per_element"]
            row.update(status="complete", verified=True, checksum=payload["checksum"],
                       kernel_ns=total_ns, wall_seconds=row["wall_ns"] / 1e9,
                       kernel_seconds=total_ns / 1e9, elements=elements,
                       arithmetic_operations=operations, ns_per_element=total_ns / elements,
                       ns_per_arithmetic_op=total_ns / operations,
                       giga_integer_ops_per_second=operations / total_ns)
        except BaseException as error:
            row.update(status="failed", error=f"{type(error).__name__}: {error}")
            row.setdefault("wall_ns", time.perf_counter_ns() - start)
            if isinstance(error, subprocess.TimeoutExpired):
                for field in ("stdout", "stderr"):
                    value = getattr(error, field)
                    row[field] = value.decode(errors="replace") if isinstance(value, bytes) else value
            raise
        finally:
            with (out / "raw-samples.jsonl").open("a") as stream:
                stream.write(json.dumps(row) + "\n")
            result["calibration_samples" if phase == "calibration" else "samples"].append(row)
            save_json(out / "results.json", result)
        return row

    try:
        for case in cases:
            repetitions = 1
            calibration_ids = []
            reason = "round_limit"
            slow_ns = 0
            for round_number in range(1, args.calibration_rounds + 1):
                order = ("baseline", "candidate") if round_number % 2 else ("candidate", "baseline")
                rows = [run_one(case, variant, repetitions, "calibration", round_number, position)
                        for position, variant in enumerate(order, 1)]
                calibration_ids.append(round_number)
                slow_ns = max(row["kernel_ns"] for row in rows)
                target_ns = args.target_seconds * 1e9
                if 0.8 * target_ns <= slow_ns <= 1.35 * target_ns:
                    reason = "target_reached"
                    break
                if repetitions == 1 and slow_ns > target_ns:
                    reason = "one_repetition_exceeds_target"
                    break
                next_repetitions = max(1, min(args.max_repetitions,
                                             math.ceil(repetitions * target_ns / slow_ns)))
                if next_repetitions == repetitions:
                    reason = "repetition_limit_or_integer_rounding"
                    break
                if round_number < args.calibration_rounds:
                    repetitions = next_repetitions
            result["calibrations"].append({"case_id": case["id"], "repetitions": repetitions,
                                           "rounds": calibration_ids, "stop_reason": reason,
                                           "slow_side_last_seconds": slow_ns / 1e9,
                                           "target_seconds": args.target_seconds})
            save_json(out / "results.json", result)
            print(f"{case['id']}: reps={repetitions}, slow={slow_ns / 1e9:.4f}s, {reason}", flush=True)
            for pair in range(1, args.pairs + 1):
                order = ("baseline", "candidate") if pair % 2 else ("candidate", "baseline")
                rows = [run_one(case, variant, repetitions, "measurement", pair, position)
                        for position, variant in enumerate(order, 1)]
                by_variant = {row["variant"]: row for row in rows}
                speedup = by_variant["baseline"]["kernel_ns"] / by_variant["candidate"]["kernel_ns"]
                print(f"  pair {pair}/{args.pairs}: kernel speedup {speedup:.4f}x", flush=True)
        for info in [guest, *qemus.values()]:
            if sha256(Path(info["path"])) != info["sha256"]:
                raise RuntimeError(f"Binary changed during measurement: {info['path']}")
        result["status"] = "complete"
    except BaseException as error:
        result.update(status="failed", error=f"{type(error).__name__}: {error}")
        raise
    finally:
        metadata["host_after"] = host_snapshot(args.affinity)
        save_json(out / "metadata.json", metadata)
        save_json(out / "results.json", result)
    subprocess.run([sys.executable, str(out / "source-snapshot/summarize.py"), str(out)], check=True)
    print(f"Completed: {out}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
