#!/usr/bin/env python3
"""Build the frozen RVV workload and measure two existing QEMU binaries."""
from datetime import datetime, timezone
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

HERE = Path(__file__).resolve().parent
BASELINE = 'fae886567b48c672977acde6b775dd7e2d2121c1'


def sha(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def save(path, data):
    tmp = path.with_suffix(path.suffix + '.tmp')
    tmp.write_text(json.dumps(data, indent=2) + '\n')
    tmp.replace(path)


def qemu_info(path):
    path = path.resolve()
    if not os.access(path, os.X_OK):
        raise ValueError(f'QEMU is not executable: {path}')
    metadata = json.loads((path.parent / 'metadata.json').read_text())
    if metadata.get('sha256') != sha(path):
        raise ValueError(f'QEMU SHA256 does not match metadata: {path}')
    if not re.fullmatch('[0-9a-f]{40}', metadata.get('commit', '')):
        raise ValueError(f'Invalid pinned QEMU commit: {path}')
    if metadata.get('target') != 'riscv64-linux-user':
        raise ValueError(f'Expected riscv64-linux-user build: {path}')
    return {'path': str(path), 'metadata': metadata}


def arguments():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--baseline', required=True, type=Path)
    parser.add_argument('--candidate', required=True, type=Path)
    parser.add_argument('--baseline-commit', default=BASELINE)
    parser.add_argument('--profile', choices=['standard', 'smoke'], default='standard')
    parser.add_argument('--affinity', default=2, type=int)
    parser.add_argument('--output', type=Path, help='New run directory; must not already exist')
    parser.add_argument('--cc', default=os.environ.get('RISCV_CROSS_CC', 'riscv64-linux-gnu-gcc-14'))
    parser.add_argument('--check-only', action='store_true', help='Validate inputs without building or measuring')
    return parser.parse_args()


def main():
    args = arguments()
    if not re.fullmatch('[0-9a-f]{40}', args.baseline_commit):
        raise ValueError('--baseline-commit must be a complete 40-character commit ID')
    protocol = json.loads((HERE / 'protocol.json').read_text())
    for name, expected in protocol['workload_sources_sha256'].items():
        if Path(name).name != name or sha(HERE / name) != expected:
            raise ValueError(f'Frozen workload source differs from protocol: {name}')
    qemus = {'baseline': qemu_info(args.baseline), 'candidate': qemu_info(args.candidate)}
    if qemus['baseline']['metadata']['commit'] != args.baseline_commit:
        raise ValueError('Baseline commit differs from --baseline-commit')
    if qemus['baseline']['metadata']['configure_args'] != qemus['candidate']['metadata']['configure_args']:
        raise ValueError('QEMU build configurations differ')
    if args.affinity not in os.sched_getaffinity(0):
        raise ValueError(f'CPU {args.affinity} is unavailable')
    compiler = shutil.which(args.cc)
    if compiler is None:
        raise ValueError(f'Cross compiler not found: {args.cc}')
    for command in ['bash', 'riscv64-linux-gnu-objdump']:
        if shutil.which(command) is None:
            raise ValueError(f'Required tool not found: {command}')
    for name in ['run-bench.py', 'summarize.py', 'README.txt']:
        if not (HERE / name).is_file():
            raise ValueError(f'Missing harness file: {name}')
    out = (args.output or HERE / 'runs' / datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S.%fZ')).resolve()
    if out.exists():
        raise ValueError(f'Refusing to overwrite an existing run: {out}')
    plan = {'protocol': protocol['version'], 'profile': args.profile,
            'performance_measurement': args.profile == 'standard',
            'profile_settings': protocol['profiles'][args.profile], 'qemu': qemus,
            'compiler': str(Path(compiler).resolve()), 'affinity': args.affinity,
            'output': str(out)}
    if args.check_only:
        print(json.dumps(plan, indent=2))
        return 0

    # One entry-point invocation at a time. This does not exclude unrelated jobs.
    with (HERE / '.workflow.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        out.mkdir(parents=True, exist_ok=False)
        workflow = {**plan, 'status': 'preparing', 'started_utc': datetime.now(timezone.utc).isoformat(),
                    'entrypoint_sha256': sha(Path(__file__)), 'commands': []}
        save(out / 'workflow.json', workflow)
        try:
            workload = out / 'workload'
            harness = out / 'harness'
            workload.mkdir()
            harness.mkdir()
            for name in protocol['workload_sources_sha256']:
                shutil.copy2(HERE / name, workload / name)
                if sha(workload / name) != protocol['workload_sources_sha256'][name]:
                    raise ValueError(f'Source changed during snapshot: {name}')
            for name in ['run.py', 'run-bench.py', 'summarize.py', 'protocol.json', 'README.txt']:
                shutil.copy2(HERE / name, harness / name)
            workflow['snapshot_sha256'] = {
                str(p.relative_to(out)): sha(p) for directory in [workload, harness]
                for p in sorted(directory.iterdir()) if p.is_file()
            }
            workflow['compiler_sha256'] = sha(compiler)
            command = ['bash', str(workload / 'build.sh')]
            workflow['commands'].append(command)
            workflow['status'] = 'building'
            save(out / 'workflow.json', workflow)
            env = dict(os.environ, RISCV_CROSS_CC=str(Path(compiler).resolve()))
            print(f'Building workload: {out}', flush=True)
            with (out / 'build.log').open('w') as log:
                subprocess.run(command, env=env, stdout=log, stderr=subprocess.STDOUT, check=True)

            assembly = (workload / 'bench.disassembly').read_text()
            targets = {'macc': 'vmacc', 'nmsac': 'vnmsac', 'madd': 'vmadd',
                       'nmsub': 'vnmsub', 'horner': 'vmadd', 'dot8': 'vmacc'}
            audit = {}
            for kernel, mnemonic in targets.items():
                match = re.search(rf'<kernel_{kernel}>:\n(.*?)(?=\n[0-9a-f]+ <)', assembly, re.S)
                count = len(re.findall(rf'\b{mnemonic}\.vv\b', match[1])) if match else 0
                if count == 0:
                    raise ValueError(f'Expected {mnemonic}.vv missing from kernel_{kernel}')
                audit[kernel] = {'instruction': mnemonic + '.vv', 'static_sites': count}
            save(out / 'opcode-audit.json', audit)
            workflow['guest_sha256'] = sha(workload / 'bench')
            save(workload / 'build-manifest.json', {
                'schema': 1,
                'guest': {'path': str(workload / 'bench'), 'sha256': workflow['guest_sha256']},
                'sources': {name: sha(workload / name) for name in protocol['workload_sources_sha256']},
                'compiler': {'path': str(Path(compiler).resolve()),
                             'sha256': workflow['compiler_sha256'],
                             'version': (workload / 'compiler-version.txt').read_text()},
                'build_command': workflow['commands'][0],
            })
            workflow['status'] = 'measuring'
            command = [sys.executable, str(harness / 'run-bench.py'),
                       '--baseline', qemus['baseline']['path'], '--candidate', qemus['candidate']['path'],
                       '--baseline-commit', args.baseline_commit, '--guest', str(workload / 'bench'),
                       '--guest-build-manifest', str(workload / 'build-manifest.json'),
                       '--protocol', str(harness / 'protocol.json'), '--profile', args.profile,
                       '--affinity', str(args.affinity), '--output', str(out / 'measurement')]
            workflow['commands'].append(command)
            save(out / 'workflow.json', workflow)
            print(f'Running {args.profile} profile; log: {out / "run.log"}', flush=True)
            with (out / 'run.log').open('w') as log:
                subprocess.run(command, stdout=log, stderr=subprocess.STDOUT, check=True)
            workflow['status'] = 'complete'
        except BaseException as error:
            workflow.update(status='failed', error=f'{type(error).__name__}: {error}')
            raise
        finally:
            workflow['finished_utc'] = datetime.now(timezone.utc).isoformat()
            save(out / 'workflow.json', workflow)
        print((out / 'measurement/summary.txt').read_text(), end='')
        print(f'Results: {out}')
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (ValueError, OSError, subprocess.CalledProcessError) as error:
        print(f'Error: {error}', file=sys.stderr)
        sys.exit(1)
