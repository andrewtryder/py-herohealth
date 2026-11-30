"""Ensure checked-in capture derivatives contain no source names or scalar values."""

import json
import re
from pathlib import Path


def test_capture_shapes_are_structure_only():
    directory = Path(__file__).resolve().parents[1] / "docs/research/capture-shapes"
    captures = list(directory.glob("*.json"))
    assert captures

    def check(value):
        if isinstance(value, dict):
            return all(
                re.fullmatch(r"field_\d+", key) and check(item) for key, item in value.items()
            )
        if isinstance(value, list):
            return all(check(item) for item in value)
        return value == "<redacted>"

    for capture in captures:
        assert check(json.loads(capture.read_text())), capture.name
