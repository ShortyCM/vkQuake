"""Verify unpacked dependency sources without requiring Git metadata."""
import hashlib
import json
from pathlib import Path


def verify_archive_source(source, revision=None):
    source = Path(source).resolve()
    identity = json.loads((source / 'SOURCE-IDENTITY.json').read_text(encoding='utf-8'))
    if revision is not None and identity['revision'] != revision:
        raise ValueError('Source revision does not match the dependency manifest: ' + str(source))
    for filename, expected in identity['files'].items():
        path = (source / filename).resolve()
        if source not in path.parents or hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            raise ValueError('Source identity check failed: ' + str(path))
    return identity
