#!/usr/bin/env python3
"""Check native execution of 16 RVV helpers under host GDB, separately from timing.

Use a symbol-bearing candidate QEMU with its sibling metadata.json, and the
extended vector guest. VLEN256/m8 exceeds the current x86/AArch64 gvec inline
unroll limit. No host feature masking or QEMU file modification is performed. Each
case must actually hit its helper and then finish the guest's scalar validation.
GDB/ptrace is required only for this optional diagnostic, not for benchmarks.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import re
import shutil
import signal
import subprocess
import sys


OPERATIONS = {"macc": "vmacc", "nmsac": "vnmsac", "madd": "vmadd", "nmsub": "vnmsub"}


def sha(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def save(path, value):
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, indent=2) + "\n")
    temporary.replace(path)


def qemu_identity(path):
    if not os.access(path, os.X_OK):
        raise ValueError(f"QEMU is not executable: {path}")
    metadata_path = path.parent / "metadata.json"
    metadata = json.loads(metadata_path.read_text())
    digest = sha(path)
    if metadata.get("sha256") != digest:
        raise ValueError(f"QEMU SHA256 differs from metadata: {path}")
    if not re.fullmatch(r"[0-9a-f]{40}", metadata.get("commit", "")):
        raise ValueError("QEMU metadata must identify a full commit")
    if metadata.get("target") != "riscv64-linux-user":
        raise ValueError("QEMU metadata must identify riscv64-linux-user")
    return {"path": str(path), "sha256": digest, "metadata": metadata,
            "metadata_path": str(metadata_path), "metadata_sha256": sha(metadata_path)}


def check_identities(qemu, guest, record):
    if qemu_identity(qemu) != record["qemu"]:
        raise RuntimeError("QEMU binary or metadata changed during the diagnostic")
    if sha(guest) != record["guest"]["sha256"]:
        raise RuntimeError("Guest binary changed during the diagnostic")


def gdb_commands(symbol):
    return f"""set pagination off
set confirm off
set breakpoint pending off
set print thread-events off
set $helper_hits = 0
break {symbol}
commands
  silent
  set $helper_hits = $helper_hits + 1
  printf "RVV_HELPER_HIT {symbol}\\n"
  disable 1
  continue
end
run
printf "RVV_HELPER_HITS %d\\n", $helper_hits
printf "RVV_HELPER_EXIT %d\\n", $_exitcode
"""


def execute(command, directory, timeout, environment):
    with (directory / "gdb.log").open("w") as log:
        process = subprocess.Popen(command, cwd=directory, env=environment,
                                   stdin=subprocess.DEVNULL, stdout=log,
                                   stderr=subprocess.STDOUT, start_new_session=True)
        try:
            return process.wait(timeout=timeout)
        except BaseException:
            # A timed-out/interrupted debugger must not leave its inferior running.
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.wait()
            raise


def validate_output(text, symbol, expected):
    lines = text.splitlines()
    if f"RVV_HELPER_HIT {symbol}" not in lines or "RVV_HELPER_HITS 1" not in lines:
        raise RuntimeError(f"No confirmed execution of {symbol}; see gdb.log")
    if "RVV_HELPER_EXIT 0" not in lines:
        raise RuntimeError("Guest did not exit normally with status 0; see gdb.log")
    objects = [json.loads(line) for line in lines if line.startswith("{")]
    if len(objects) != 1 or objects[0].get("verified") is not True:
        raise RuntimeError("Expected one successful guest scalar-validation record")
    guest = objects[0]
    for field, value in expected.items():
        if guest.get(field) != value:
            raise RuntimeError(f"Guest field {field} differs: {guest.get(field)!r} != {value!r}")
    if not re.fullmatch(r"[0-9a-f]{16}", guest.get("checksum", "")):
        raise RuntimeError("Guest checksum is missing or malformed")
    return guest


def report(output, record):
    save(output / "summary.json", record)
    passed = sum(case["status"] == "complete" for case in record["cases"])
    lines = ["RVV native helper execution diagnostic", f"Status: {record['status']}",
             f"Confirmed helper executions with scalar validation: {passed}/16",
             "Host GDB diagnostic only; elapsed guest values are not performance samples.",
             "Each breakpoint is disabled after its first hit; counts are not call totals.", ""]
    for case in record["cases"]:
        lines.append(f"{case['symbol']}: {case['status']}")
    if record.get("error"):
        lines.extend(["", record["error"]])
    (output / "summary.txt").write_text("\n".join(lines) + "\n")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--qemu", type=Path, required=True)
    parser.add_argument("--guest", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True, help="New directory; never overwritten")
    parser.add_argument("--gdb", default="gdb")
    parser.add_argument("--timeout", type=float, default=120, help="Seconds per case")
    args = parser.parse_args(argv)
    if not math.isfinite(args.timeout) or args.timeout <= 0:
        parser.error("--timeout must be finite and positive")
    qemu, guest, output = (path.expanduser().resolve() for path in
                            (args.qemu, args.guest, args.output))
    output.mkdir(parents=True, exist_ok=False)
    record = {"schema": 1, "status": "running", "performance_measurement": False,
              "started_utc": datetime.now(timezone.utc).isoformat(), "cases": [],
              "host": {"system": platform.system(), "machine": platform.machine()},
              "arguments": {name: str(value) if isinstance(value, Path) else value
                            for name, value in vars(args).items()},
              "policy": "native host features; first-hit breakpoints; full guest scalar validation"}
    report(output, record)
    try:
        record["qemu"] = qemu_identity(qemu)
        if not os.access(guest, os.X_OK):
            raise ValueError(f"Guest is not executable: {guest}")
        record["guest"] = {"path": str(guest), "sha256": sha(guest)}
        source = Path(__file__).resolve()
        shutil.copy2(source, output / "check-helpers.py")
        record["diagnostic_sha256"] = sha(output / "check-helpers.py")
        gdb = shutil.which(args.gdb)
        if not gdb:
            raise ValueError(f"Host GDB was not found: {args.gdb}")
        environment = {key: value for key, value in os.environ.items()
                       if not key.startswith("QEMU_") and key not in ("LD_PRELOAD", "LD_LIBRARY_PATH")}
        environment.update(LC_ALL="C", DEBUGINFOD_URLS="")
        help_text = subprocess.check_output([gdb, "--help"], env=environment, text=True, timeout=30)
        child_result = "--return-child-result" in help_text
        record["gdb"] = {"path": str(Path(gdb).resolve()), "sha256": sha(gdb),
                         "return_child_result": child_result,
                         "version": subprocess.check_output([gdb, "--version"], env=environment,
                                                            text=True, timeout=30).splitlines()[0]}
        for kernel, instruction in OPERATIONS.items():
            for sew in (8, 16, 32, 64):
                symbol = f"target_riscv_helper_vec_{instruction}{sew}"
                vlmax = 256 // (sew // 8)
                n = 2 * vlmax + 3
                expected = {"kernel": kernel, "n": n, "stages": 8, "row_length": n,
                            "repetitions": 1, "warmups": 1, "sew": sew,
                            "lmul": "m8", "tail_policy": "ta", "vlenb": 32}
                directory = output / f"{kernel}-e{sew}"
                directory.mkdir()
                script = directory / "commands.gdb"
                script.write_text(gdb_commands(symbol))
                command = [gdb, "-q", "-nx", "-batch",
                           "-iex", "set auto-load off", "-iex", "set debuginfod enabled off"]
                if child_result:
                    command.append("--return-child-result")
                command.extend(["-x", str(script), "--args", str(qemu), "-cpu",
                                "rv64,v=true,vlen=256,elen=64", str(guest), kernel,
                                str(n), "8", str(n), "1", "1", str(sew), "m8", "ta"])
                case = {"symbol": symbol, "status": "running", "expected": expected,
                        "vlmax": vlmax, "command": command, "directory": str(directory)}
                record["cases"].append(case)
                report(output, record)
                try:
                    check_identities(qemu, guest, record)
                    try:
                        case["returncode"] = execute(command, directory, args.timeout, environment)
                    finally:
                        check_identities(qemu, guest, record)
                    text = (directory / "gdb.log").read_text()
                    if case["returncode"]:
                        if "ptrace" in text or "Could not trace" in text:
                            raise RuntimeError("Host GDB could not trace QEMU. Run this separate diagnostic "
                                               "where ptrace is permitted; see gdb.log. Normal benchmarks do not require GDB.")
                        raise RuntimeError(f"GDB/guest exited with status {case['returncode']}; see {directory / 'gdb.log'}")
                    case["guest_output"] = validate_output(text, symbol, expected)
                    case.update(status="complete", first_hit_observed=True)
                except BaseException as error:
                    case.update(status="failed", error=str(error), exception=type(error).__name__)
                    raise
                report(output, record)
                print(f"{symbol}: executed and scalar-verified", flush=True)
        check_identities(qemu, guest, record)
        record["status"] = "complete"
        return 0
    except (Exception, KeyboardInterrupt) as error:
        record.update(status="failed", error=str(error), exception=type(error).__name__)
        print(f"Helper diagnostic failed: {error}", file=sys.stderr)
        return 130 if isinstance(error, KeyboardInterrupt) else 1
    finally:
        record["finished_utc"] = datetime.now(timezone.utc).isoformat()
        report(output, record)
        print(f"Diagnostic evidence: {output}", flush=True)


if __name__ == "__main__":
    sys.exit(main())
