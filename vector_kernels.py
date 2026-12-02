"""Adapt the fixed RVV array-kernel workflow to the shared benchmark interface."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys

import configuration
import run as build

HERE = Path(__file__).resolve().parent
WORKFLOW = HERE / 'vector'
DEFAULT_AFFINITY = '2'


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def arguments(argv):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('--case', choices=['standard', 'smoke'], default='standard',
                        help='Fixed protocol profile; smoke checks the workflow, not performance')
    parser.add_argument('--cross-cc', default='riscv64-linux-gnu-gcc-14')
    parser.add_argument('--data-dir', type=Path, default=build.DEFAULT_DATA)
    parser.add_argument('--output', type=Path, help='New result root, including workload and measurements')
    parser.set_defaults(qemu=None, qemu_commit=[], reference=None, affinity=DEFAULT_AFFINITY)
    return parser.parse_args(argv)


def protocol_record():
    workload = configuration.documents()['vector-kernels']
    definition = workload['definition']
    parent = Path(workload['path']).parent
    source = (parent / definition['source']['path']).resolve()
    path = (parent / definition['protocol']['path']).resolve()
    if source != WORKFLOW.resolve() or path != (WORKFLOW / 'protocol.json').resolve():
        raise ValueError('vector-kernels must use the in-repository fixed RVV workflow and protocol')
    protocol = json.loads(path.read_text())
    if protocol.get('schema') != 1 or protocol.get('version') != definition['protocol']['version']:
        raise ValueError('Vector workload definition and protocol version differ')
    for name, expected in protocol['workload_sources_sha256'].items():
        if Path(name).name != name or sha(source / name) != expected:
            raise ValueError(f'Frozen vector workload source differs from protocol: {name}')
    return {'path': str(path), 'sha256': sha(path), 'definition': protocol}


def single_cpu(value):
    requested = configuration.parse_affinity(value if value is not None else DEFAULT_AFFINITY)
    if len(requested) != 1:
        raise ValueError('vector-kernels requires exactly one --affinity CPU; multiple CPUs are not supported')
    return next(iter(requested))


def plan_details(args):
    """Read local definitions only; no binaries, compiler calls, writes or affinity changes."""
    cpu = single_cpu(args.affinity)
    record = protocol_record()
    protocol = record['definition']
    settings = protocol['profiles'][args.case]
    cases = []
    for kernel in settings['kernels']:
        for n in settings['sizes']:
            for vlen in settings['vlens']:
                cases.append(dict(kernel=kernel, n=n, row_length=n, stages=settings['stages'],
                                  vlen=vlen, group='normal'))
    if not settings['no_short_rows']:
        for kernel in ['macc', 'madd']:
            if kernel in settings['kernels']:
                for vlen in settings['vlens']:
                    cases.append(dict(kernel=kernel, n=65535, row_length=3,
                                      stages=settings['stages'], vlen=vlen, group='shortrows'))
    return dict(protocol=record, profile=args.case, profile_settings=settings,
                performance_measurement=args.case == 'standard', affinity_cpu=cpu,
                element_type=protocol['element_type'], sew=protocol['sew'], lmul=protocol['lmul'],
                cases=cases, case_count=len(cases), formal_sample_count=len(cases) * 2 * settings['pairs'],
                calibration='Same repetition count for both QEMUs, calibrated toward target_seconds on slower side',
                pair_order='Alternating AB/BA',
                timing_scope=protocol['policy']['timing'], sample_policy=protocol['policy']['samples'],
                interpretation=protocol['policy']['smoke'] if args.case == 'smoke' else
                               'Compare complete warmed kernel execution on the same host',
                entrypoint=str(WORKFLOW / 'run.py'))


def assignments(entries, description):
    result = {}
    for entry in entries or []:
        label, sep, value = entry.partition('=')
        if not sep or not re.fullmatch(r'[a-zA-Z0-9_-]+', label) or not value or label in result:
            raise ValueError(f'{description} requires distinct LABEL=VALUE entries')
        result[label] = value
    return result


def qemu_records(args):
    paths = assignments(args.qemu, '--qemu')
    expected = assignments(args.qemu_commit, '--qemu-commit')
    if len(paths) != 2:
        raise ValueError('vector-kernels requires exactly two QEMU variants')
    if set(expected) - set(paths):
        raise ValueError('--qemu-commit refers to an unknown QEMU label')
    reference = args.reference or next(iter(paths))
    if reference not in paths:
        raise ValueError(f'Unknown reference QEMU: {reference}')
    result = []
    for label, filename in sorted(paths.items(), key=lambda item: item[0] != reference):
        path = Path(filename).expanduser().resolve()
        if not path.is_file() or not os.access(path, os.X_OK):
            raise ValueError(f'QEMU is not executable: {path}')
        metadata_path = path.parent / 'metadata.json'
        metadata = json.loads(metadata_path.read_text())
        digest = sha(path)
        if metadata.get('sha256') != digest:
            raise ValueError(f'QEMU binary does not match its metadata: {label}')
        commit = metadata.get('commit')
        if not isinstance(commit, str) or not re.fullmatch('[0-9a-f]{40}', commit):
            raise ValueError(f'QEMU metadata requires a full pinned commit: {label}')
        if label in expected and (not re.fullmatch('[0-9a-fA-F]{40}', expected[label]) or
                                  expected[label].lower() != commit):
            raise ValueError(f'QEMU commit conflicts with its metadata: {label}')
        if metadata.get('target') != 'riscv64-linux-user':
            raise ValueError(f'Expected a riscv64-linux-user QEMU build: {label}')
        options = metadata.get('configure_args')
        if not isinstance(options, list) or not options or any(not isinstance(x, str) for x in options):
            raise ValueError(f'QEMU metadata requires recorded configure_args: {label}')
        result.append(dict(label=label, path=str(path), sha256=digest, commit=commit,
                           build_metadata=metadata, metadata_path=str(metadata_path),
                           metadata_sha256=sha(metadata_path)))
    if result[0]['build_metadata']['configure_args'] != result[1]['build_metadata']['configure_args']:
        raise ValueError('The two QEMU build configurations differ')
    return result


def source_records(args):
    """Capture adapter/config sources before execution; persist after the workflow creates its root."""
    files = {name: HERE / name for name in ['vector_kernels.py', 'bench.py', 'configuration.py', 'reproduce.sh']}
    workload = configuration.documents()['vector-kernels']
    files['workload.yml'] = Path(workload['path'])
    if getattr(args, 'experiment_record', None):
        files['experiment.yml'] = Path(args.experiment_record['path'])
    files['recipe.yml'] = HERE / 'recipes' / ('rvv-integer-smoke.yml' if args.case == 'smoke' else 'rvv-integer.yml')
    return {name: (str(path.resolve()), path.read_bytes()) for name, path in files.items()}


def main(*, prepared_args):
    args = prepared_args
    plan = plan_details(args)
    qemus = qemu_records(args)
    cpu = plan['affinity_cpu']
    inherited = sorted(os.sched_getaffinity(0))
    if cpu not in inherited:
        raise ValueError(f'CPU {cpu} is unavailable in the inherited affinity mask')
    output = (args.output or args.data_dir / 'vector-kernels' /
              datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S.%fZ')).resolve()
    if output.exists():
        raise ValueError(f'Refusing to overwrite an existing run: {output}')
    sources = source_records(args)
    command = [sys.executable, str(WORKFLOW / 'run.py'),
               '--baseline', qemus[0]['path'], '--candidate', qemus[1]['path'],
               '--baseline-commit', qemus[0]['commit'], '--profile', args.case,
               '--affinity', str(cpu), '--cc', args.cross_cc, '--output', str(output)]
    completed = None
    try:
        print(f'RVV {args.case} results: {output}', flush=True)
        completed = subprocess.run(command, capture_output=True, text=True)
        if completed.returncode:
            raise RuntimeError(f'RVV workflow failed with status {completed.returncode}:\n'
                               f'{completed.stdout}{completed.stderr}')
        for variant in qemus:
            build.verify_qemu(variant)
    finally:
        if output.is_dir():
            if completed is not None:
                (output / 'adapter.log').write_text(completed.stdout + completed.stderr)
            destination = output / 'bench-source-snapshot'
            destination.mkdir()
            records = {}
            for name, (original, contents) in sources.items():
                (destination / name).write_bytes(contents)
                records[name] = dict(path=original, sha256=hashlib.sha256(contents).hexdigest(),
                                     snapshot=str((destination / name).relative_to(output)))
            (output / 'bench-source-records.json').write_text(json.dumps(records, indent=2) + '\n')
            actual_mask = None
            measured = output / 'measurement/metadata.json'
            if measured.is_file():
                actual_mask = json.loads(measured.read_text())['host_before']['affinity']
            configuration.write_manifest(output, args, qemus, ['vector-kernels'],
                                         dict(requested=[cpu], inherited=inherited, effective=actual_mask),
                                         runner='vector-kernels', runner_plan=plan, command=command,
                                         source_records=records,
                                         label_mapping={'baseline': qemus[0]['label'], 'candidate': qemus[1]['label']},
                                         output_root=str(output))
    build.print_summary(output / 'measurement/summary.txt')
    print(f'Results: {output}', flush=True)
    return 0
