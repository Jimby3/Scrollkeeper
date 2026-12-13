import os
import tempfile
from pathlib import Path

from merger import format_timestamp, merge_and_write, words_to_utterances


def test_format_timestamp_zero():
    assert format_timestamp(0) == "00:00:00"


def test_format_timestamp_under_a_minute():
    assert format_timestamp(75) == "00:01:15"


def test_format_timestamp_over_an_hour():
    assert format_timestamp(3723) == "01:02:03"


def test_merge_and_write_sorts_by_timestamp():
    # gap > 8 s between Alice's lines keeps them as separate utterances
    segments = [
        (5.0, "Alice", "Second line"),
        (2.0, "Bob", "First line"),
        (20.0, "Alice", "Third line"),
    ]
    with tempfile.TemporaryDirectory() as tmp:
        path = merge_and_write(segments, tmp)
        lines = path.read_text().splitlines()
    assert lines[0] == "[Bob 00:00:02]: First line"
    assert lines[1] == "[Alice 00:00:05]: Second line"
    assert lines[2] == "[Alice 00:00:20]: Third line"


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
        assert path.name.endswith(".txt")
        assert len(path.stem) >= len("YYYY-MM-DD")


def test_words_to_utterances_simultaneous_speakers():
    # Alice and Bob speak at the same time — their words interleave by timestamp.
    # Each speaker's words should be grouped into their own utterances, not
    # fragmented into single-word lines.
    words = [
        (1.0, "Alice", "hello"),
        (1.1, "Bob", "hey"),
        (1.3, "Alice", "how"),
        (1.4, "Bob", "there"),
        (1.6, "Alice", "are"),
        (1.7, "Bob", "friend"),
        (1.9, "Alice", "you"),
    ]
    result = words_to_utterances(words)
    texts = {speaker: text for _, speaker, text in result}
    assert texts["Alice"] == "hello how are you"
    assert texts["Bob"] == "hey there friend"
