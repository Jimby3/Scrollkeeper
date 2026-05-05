import os
import tempfile
from pathlib import Path

import pytest

from merger import format_timestamp, merge_and_write


def test_format_timestamp_zero():
    assert format_timestamp(0) == "00:00:00"


def test_format_timestamp_under_a_minute():
    assert format_timestamp(75) == "00:01:15"


def test_format_timestamp_over_an_hour():
    assert format_timestamp(3723) == "01:02:03"


def test_merge_and_write_sorts_by_timestamp():
    segments = [
        (5.0, "Alice", "Second line"),
        (2.0, "Bob", "First line"),
        (8.5, "Alice", "Third line"),
    ]
    with tempfile.TemporaryDirectory() as tmp:
        path = merge_and_write(segments, tmp)
        lines = path.read_text().splitlines()
    assert lines[0] == "[Bob 00:00:02]: First line"
    assert lines[1] == "[Alice 00:00:05]: Second line"
    assert lines[2] == "[Alice 00:00:08]: Third line"


def test_merge_and_write_creates_output_dir_if_missing():
    segments = [(1.0, "Alice", "test")]
    with tempfile.TemporaryDirectory() as tmp:
        nested = os.path.join(tmp, "a", "b")
        path = merge_and_write(segments, nested)
        assert path.exists()


def test_merge_and_write_filename_contains_timestamp():
    segments = [(1.0, "Alice", "test")]
    with tempfile.TemporaryDirectory() as tmp:
        path = merge_and_write(segments, tmp)
        assert path.name.endswith("_session.txt")
        assert len(path.stem) > len("_session")
