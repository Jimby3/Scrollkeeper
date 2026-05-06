import io
import json
import wave
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from transcribe import (
    BYTES_PER_SECOND,
    CHANNELS,
    SAMPLE_RATE,
    SAMPLE_WIDTH,
    byte_offset_to_time,
    load_manifest,
    load_state,
    pcm_to_wav,
    save_state,
)


def test_pcm_to_wav_produces_valid_wav():
    pcm = bytes(SAMPLE_RATE * CHANNELS * SAMPLE_WIDTH)  # 1 s silence
    wav_bytes = pcm_to_wav(pcm)
    buf = io.BytesIO(wav_bytes)
    with wave.open(buf, "rb") as wf:
        assert wf.getnchannels() == CHANNELS
        assert wf.getsampwidth() == SAMPLE_WIDTH
        assert wf.getframerate() == SAMPLE_RATE
        assert wf.getnframes() == SAMPLE_RATE


def test_byte_offset_to_time_zero():
    assert byte_offset_to_time(0.0, 0) == 0.0


def test_byte_offset_to_time_one_second():
    assert byte_offset_to_time(0.0, BYTES_PER_SECOND) == pytest.approx(1.0)


def test_byte_offset_to_time_with_session_offset():
    # User joined 5 s into session; 1 s of audio → absolute time 6.0
    assert byte_offset_to_time(5.0, BYTES_PER_SECOND) == pytest.approx(6.0)


def test_load_manifest(tmp_path):
    manifest = {
        "session_id": "2026-05-05_14-00-00",
        "transcript_path": str(tmp_path / "session.txt"),
        "whisper_model": "large-v3",
        "users": [],
    }
    (tmp_path / "manifest.json").write_text(json.dumps(manifest))
    loaded = load_manifest(tmp_path)
    assert loaded["session_id"] == "2026-05-05_14-00-00"
    assert loaded["users"] == []


def test_load_state_missing_returns_defaults(tmp_path):
    assert load_state(tmp_path) == {"offsets": {}, "segments": []}


def test_save_and_load_roundtrip(tmp_path):
    state = {"offsets": {"123": 4096}, "segments": [[1.5, "Alice", "hello"]]}
    save_state(tmp_path, state)
    loaded = load_state(tmp_path)
    assert loaded["offsets"]["123"] == 4096
    assert loaded["segments"][0] == [1.5, "Alice", "hello"]


def test_run_writes_transcript_and_state(tmp_path):
    transcript_path = tmp_path / "session.txt"
    manifest = {
        "session_id": "test",
        "transcript_path": str(transcript_path),
        "whisper_model": "large-v3",
        "users": [{"user_id": "111", "username": "Alice", "session_offset": 0.0}],
    }
    (tmp_path / "manifest.json").write_text(json.dumps(manifest))
    (tmp_path / "111.pcm").write_bytes(bytes(BYTES_PER_SECOND * 3))  # 3 s silence

    from transcribe import run

    with patch("transcribe.WhisperModel") as MockModel:
        seg = MagicMock()
        seg.start = 0.5
        seg.text = " Hello world"
        instance = MagicMock()
        instance.transcribe.return_value = (iter([seg]), MagicMock())
        MockModel.return_value = instance
        run(tmp_path, model_name="large-v3", final=True)

    state = load_state(tmp_path)
    assert state["offsets"]["111"] == BYTES_PER_SECOND * 3
    assert len(state["segments"]) == 1
    assert state["segments"][0][1] == "Alice"
    assert state["segments"][0][2] == "Hello world"
    assert "[Alice" in transcript_path.read_text()


def test_run_skips_short_chunk_without_final_flag(tmp_path):
    transcript_path = tmp_path / "session.txt"
    manifest = {
        "session_id": "test",
        "transcript_path": str(transcript_path),
        "whisper_model": "large-v3",
        "users": [{"user_id": "222", "username": "Bob", "session_offset": 0.0}],
    }
    (tmp_path / "manifest.json").write_text(json.dumps(manifest))
    (tmp_path / "222.pcm").write_bytes(bytes(BYTES_PER_SECOND))  # 1 s — below MIN_CHUNK_BYTES

    from transcribe import run

    with patch("transcribe.WhisperModel") as MockModel:
        MockModel.return_value = MagicMock()
        run(tmp_path, model_name="large-v3", final=False)
        MockModel.return_value.transcribe.assert_not_called()
