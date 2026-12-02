#!/usr/bin/env python3
"""Return success only for an intact recorded default native/static user build."""
import hashlib
import json
import os
from pathlib import Path
import sys


def matches(binary, commit):
    try:
        metadata = json.loads((binary.parent / 'metadata.json').read_text())
        if not isinstance(metadata, dict) or not os.access(binary, os.X_OK):
            return False
        expected = ['--target-list=riscv64-linux-user', '--disable-werror', '--disable-docs', '--static']
        if (metadata.get('commit') != commit or metadata.get('target') != 'riscv64-linux-user'
                or metadata.get('configure_args') != expected):
            return False
        with binary.open('rb') as stream:
            digest = hashlib.file_digest(stream, 'sha256').hexdigest()
        return metadata.get('sha256') == digest
    except (OSError, ValueError, TypeError):
        return False


if __name__ == '__main__':
    sys.exit(0 if len(sys.argv) == 3 and matches(Path(sys.argv[1]), sys.argv[2]) else 1)
