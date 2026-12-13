"""Stable catalog version used in previews and conditional reviews."""
import hashlib
import json


def record_version(fields):
    return hashlib.sha256(json.dumps(fields, sort_keys=True, separators=(',', ':'),
                                     ensure_ascii=False).encode()).hexdigest()
