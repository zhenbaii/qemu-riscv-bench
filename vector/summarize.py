#!/usr/bin/env python3
"""Summarize all paired RVV kernel samples, without removing slow observations."""
import argparse
import csv
import json
from pathlib import Path
import statistics


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_directory", type=Path)
    args = parser.parse_args()
    out = args.run_directory.resolve()
    result = json.loads((out / "results.json").read_text())
    if result["status"] != "complete":
        raise RuntimeError("Refusing to summarize an incomplete run as a complete experiment")
    wanted_pairs = result["metadata"]["arguments"]["pairs"]
    cases = result["cases"]
    if len(result["samples"]) != len(cases) * wanted_pairs * 2:
        raise RuntimeError("The measured sample count does not match the planned cases/pairs")
    summary = {"schema": 1, "status": "complete", "run_directory": str(out),
               "qemu": result["metadata"]["qemu"], "guest": result["metadata"]["guest"],
               "protocol": result["metadata"]["protocol"],
               "profile": result["metadata"]["profile"],
               "profile_matches_protocol": result["metadata"]["profile_matches_protocol"],
               "measurement_class": result["metadata"]["measurement_class"],
               "source_binary_correspondence": result["metadata"]["source_binary_correspondence"],
               "metric": "kernel speedup = median baseline total_ns / median candidate total_ns",
               "all_samples_retained": True, "calibration_excluded": True,
               "normalization": "elements = n * repetitions; arithmetic ops = elements * (2, or 2*stages for horner/dot8)",
               "cases": []}
    raw_csv = []
    compact_csv = []
    lines = ["RVV integer kernel benchmark", "", "All measured samples retained; calibration excluded.",
             "Times below are guest kernel medians. Process wall time also includes startup, initialization and verification.",
             "Speedup = baseline / candidate; greater than 1 means the candidate is faster.", "",
             "case, repetitions, baseline ns/element, candidate ns/element, kernel speedup, process-wall speedup"]
    lines[2:2] = [f"Protocol: {summary['protocol']['version']} ({summary['protocol']['sha256']})",
                  f"Profile: {summary['profile']}; matches protocol: {summary['profile_matches_protocol']}; "
                  f"class: {summary['measurement_class']}", ""]
    lines.insert(5, f"Source/binary association: {summary['source_binary_correspondence']}")
    if summary["profile"] == "smoke":
        lines.insert(5, "SMOKE: workflow/correctness check only; not for performance conclusions.")
        summary["interpretation"] = "workflow/correctness check only; not for performance conclusions"
    elif not summary["profile_matches_protocol"]:
        lines.insert(5, "CUSTOM DIAGNOSTIC: settings differ from the fixed protocol; do not mix with standard results.")
        summary["interpretation"] = "custom diagnostic; settings differ from the fixed protocol"
    for case in cases:
        dimensions = {key: case[key] for key in
                      ("sew", "lmul", "tail_policy", "vlmax", "vector_bytes", "gvec_eligible_full")}
        rows = [row for row in result["samples"] if row["case_id"] == case["id"]]
        if any(row["status"] != "complete" or row.get("verified") is not True for row in rows):
            raise RuntimeError(f"Unverified sample: {case['id']}")
        if len({json.dumps(row["checksum"], sort_keys=True) for row in rows}) != 1:
            raise RuntimeError(f"Checksum differs across measured samples: {case['id']}")
        repetitions = {row["repetitions"] for row in rows}
        if len(repetitions) != 1:
            raise RuntimeError(f"Unequal repetition counts: {case['id']}")
        measured = {}
        stats = {}
        for variant in ("baseline", "candidate"):
            selected = sorted([row for row in rows if row["variant"] == variant], key=lambda row: row["pair"])
            if [row["pair"] for row in selected] != list(range(1, wanted_pairs + 1)):
                raise RuntimeError(f"Missing/duplicate pairs: {case['id']} / {variant}")
            measured[variant] = selected
            stats[variant] = {"samples": len(selected)}
            for metric in ("kernel_ns", "wall_ns", "ns_per_element", "ns_per_arithmetic_op", "giga_integer_ops_per_second"):
                values = [row[metric] for row in selected]
                stats[variant][metric] = {"median": statistics.median(values), "min": min(values),
                                           "max": max(values),
                                           "stdev": statistics.stdev(values) if len(values) > 1 else None}
            for row in selected:
                raw_csv.append({"protocol_version": summary["protocol"]["version"],
                                "profile": summary["profile"], "measurement_class": summary["measurement_class"],
                                "case_id": case["id"], "group": case["group"], "kernel": case["kernel"],
                                "n": case["n"], "stages": case["stages"], "row_length": case["row_length"],
                                "vlen": case["vlen"], **dimensions, **{key: row[key] for key in
                                ("variant", "pair", "order_position", "repetitions", "warmups", "kernel_ns",
                                 "wall_ns", "ns_per_element", "ns_per_arithmetic_op", "giga_integer_ops_per_second",
                                 "checksum", "verified")}})
        pairs = []
        for baseline, candidate in zip(measured["baseline"], measured["candidate"], strict=True):
            pairs.append({"pair": baseline["pair"],
                          "kernel_speedup": baseline["kernel_ns"] / candidate["kernel_ns"],
                          "kernel_candidate_over_baseline": candidate["kernel_ns"] / baseline["kernel_ns"],
                          "kernel_change_percent": 100 * (candidate["kernel_ns"] / baseline["kernel_ns"] - 1),
                          "wall_speedup": baseline["wall_ns"] / candidate["wall_ns"]})
        kernel_speedup = stats["baseline"]["kernel_ns"]["median"] / stats["candidate"]["kernel_ns"]["median"]
        wall_speedup = stats["baseline"]["wall_ns"]["median"] / stats["candidate"]["wall_ns"]["median"]
        entry = {**case, "repetitions": next(iter(repetitions)), "statistics": stats,
                 "kernel_speedup": kernel_speedup, "wall_speedup": wall_speedup,
                 "paired_kernel_speedup_median": statistics.median(pair["kernel_speedup"] for pair in pairs),
                 "paired_samples": pairs, "checksums_match": True, "all_verified": True}
        summary["cases"].append(entry)
        compact = {"protocol_version": summary["protocol"]["version"],
                   "profile": summary["profile"], "measurement_class": summary["measurement_class"],
                   "case_id": case["id"], "group": case["group"], "kernel": case["kernel"],
                   "n": case["n"], "stages": case["stages"], "row_length": case["row_length"],
                   "vlen": case["vlen"], **dimensions, "repetitions": entry["repetitions"],
                   "baseline_ns_per_element": stats["baseline"]["ns_per_element"]["median"],
                   "candidate_ns_per_element": stats["candidate"]["ns_per_element"]["median"],
                   "kernel_speedup": kernel_speedup, "wall_speedup": wall_speedup,
                   "paired_kernel_speedup_median": entry["paired_kernel_speedup_median"]}
        compact_csv.append(compact)
        lines.append(f"{case['id']}, {entry['repetitions']}, {compact['baseline_ns_per_element']:.6f}, "
                     f"{compact['candidate_ns_per_element']:.6f}, {kernel_speedup:.6f}, {wall_speedup:.6f}")
    (out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    (out / "summary.txt").write_text("\n".join(lines) + "\n")
    for filename, rows in [("samples.csv", raw_csv), ("summary.csv", compact_csv)]:
        with (out / filename).open("w", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
    print("\n".join(lines), flush=True)


if __name__ == "__main__":
    main()
