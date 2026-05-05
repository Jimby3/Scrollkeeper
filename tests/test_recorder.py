import io
import wave

import pytest

from recorder import TimedSink, SAMPLE_RATE, CHANNELS, SAMPLE_WIDTH


def _pcm(frames: int = 960) -> bytes:
    """Silent PCM: `frames` frames at stereo 16-bit = frames * 4 bytes."""
    return b"\x00" * frames * CHANNELS * SAMPLE_WIDTH


def test_write_adds_user_to_known_ids():
    sink = TimedSink()
    sink.write(_pcm(), 123)
    assert 123 in sink.user_ids


def test_write_two_users_tracked_independently():
    sink = TimedSink()
    sink.write(_pcm(), 1)
    sink.write(_pcm(), 2)
    assert 1 in sink.user_ids
    assert 2 in sink.user_ids


def test_first_user_offset_is_near_zero():
    sink = TimedSink()
    sink.write(_pcm(), 99)
    assert sink.offset_for(99) < 0.1


def test_second_user_offset_is_larger_than_first():
    import time as _time
    sink = TimedSink()
    sink.write(_pcm(), 1)
    _time.sleep(0.05)
    sink.write(_pcm(), 2)
    assert sink.offset_for(2) > sink.offset_for(1)


def test_to_wav_is_valid_wav_file():
    sink = TimedSink()
    frames = 4800  # 0.1 s at 48 kHz
    sink.write(_pcm(frames), 42)
    buf = sink.to_wav(42)
    with wave.open(buf, "rb") as wf:
        assert wf.getnchannels() == CHANNELS
        assert wf.getsampwidth() == SAMPLE_WIDTH
        assert wf.getframerate() == SAMPLE_RATE
        assert wf.getnframes() == frames


def test_to_wav_concatenates_multiple_writes():
    sink = TimedSink()
    sink.write(_pcm(960), 7)
    sink.write(_pcm(960), 7)
    buf = sink.to_wav(7)
    with wave.open(buf, "rb") as wf:
        assert wf.getnframes() == 1920
