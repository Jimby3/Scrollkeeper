import io
import json
import wave
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

import transcribe as _transcribe_module

@pytest.fixture(autouse=True)
def reset_model():
    _transcribe_module._model = None
    yield
    _transcribe_module._model = None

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
    assert load_state(tmp_path) == {"offsets": {}, "segments": [], "last_ts": None}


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
        word = MagicMock()
        word.start = 0.5
        word.word = " Hello world"
        seg = MagicMock()
        seg.words = [word]
        seg.no_speech_prob = 0.0
        seg.compression_ratio = 1.0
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


def test_transcribe_user_returns_user_id_offset_and_words(tmp_path):
    user = {"user_id": "111", "username": "Alice", "session_offset": 0.0}
    (tmp_path / "111.pcm").write_bytes(bytes(BYTES_PER_SECOND * 6))

    word = MagicMock()
    word.start = 1.0
    word.word = " hello"
    seg = MagicMock()
    seg.words = [word]
    seg.no_speech_prob = 0.0
    seg.compression_ratio = 1.0
    model = MagicMock()
    model.transcribe.return_value = (iter([seg]), MagicMock())

    from transcribe import transcribe_user
    user_id, new_offset, words, trimmed_bytes = transcribe_user(
        user, tmp_path, model, from_byte=0, final=True
    )

    assert user_id == "111"
    assert new_offset == BYTES_PER_SECOND * 6
    assert len(words) == 1
    assert words[0] == (pytest.approx(1.0), "Alice", "hello")


def test_transcribe_user_skips_short_chunk_when_not_final(tmp_path):
    user = {"user_id": "222", "username": "Bob", "session_offset": 0.0}
    (tmp_path / "222.pcm").write_bytes(bytes(BYTES_PER_SECOND))  # 1 s — below MIN_CHUNK_BYTES

    model = MagicMock()
    from transcribe import transcribe_user
    user_id, new_offset, words, trimmed_bytes = transcribe_user(
        user, tmp_path, model, from_byte=0, final=False
    )

    model.transcribe.assert_not_called()
    assert words == []
    assert new_offset == 0  # no progress made


def test_transcribe_user_returns_empty_for_missing_pcm(tmp_path):
    user = {"user_id": "999", "username": "Ghost", "session_offset": 0.0}
    model = MagicMock()

    from transcribe import transcribe_user
    user_id, new_offset, words, trimmed_bytes = transcribe_user(
        user, tmp_path, model, from_byte=0, final=True
    )

    model.transcribe.assert_not_called()
    assert user_id == "999"
    assert new_offset == 0
    assert words == []


def test_run_processes_multiple_users_in_parallel(tmp_path):
    from threading import Barrier

    transcript_path = tmp_path / "session.txt"
    manifest = {
        "session_id": "test",
        "transcript_path": str(transcript_path),
        "whisper_model": "large-v3",
        "start_ms": 1_700_000_000_000,
        "users": [
            {"user_id": "111", "username": "Alice", "session_offset": 0.0},
            {"user_id": "222", "username": "Bob", "session_offset": 0.0},
        ],
    }
    (tmp_path / "manifest.json").write_text(json.dumps(manifest))
    (tmp_path / "111.pcm").write_bytes(bytes(BYTES_PER_SECOND * 6))
    (tmp_path / "222.pcm").write_bytes(bytes(BYTES_PER_SECOND * 6))

    # A Barrier(2) requires both threads to arrive before either proceeds.
    # With sequential execution the second thread never starts while the first
    # is blocked, causing BrokenBarrierError (timeout). Parallel execution
    # allows both threads to arrive and the barrier releases immediately.
    barrier = Barrier(2, timeout=3)

    def parallel_transcribe(path, **kwargs):
        barrier.wait()
        return iter([]), MagicMock()

    from transcribe import run
    with patch("transcribe.WhisperModel") as MockModel:
        MockModel.return_value.transcribe.side_effect = parallel_transcribe
        n = run(tmp_path, model_name="large-v3", final=True)

    assert MockModel.return_value.transcribe.call_count == 2
    assert isinstance(n, int)


def test_worker_loop_sends_ready_then_ok(tmp_path, capsys, monkeypatch):
    import io as _io
    transcript_path = tmp_path / "session.txt"
    manifest = {
        "session_id": "test",
        "transcript_path": str(transcript_path),
        "whisper_model": "large-v3",
        "start_ms": 1_700_000_000_000,
        "users": [{"user_id": "111", "username": "Alice", "session_offset": 0.0}],
    }
    (tmp_path / "manifest.json").write_text(json.dumps(manifest))
    (tmp_path / "111.pcm").write_bytes(bytes(BYTES_PER_SECOND * 6))

    request = json.dumps({"session_dir": str(tmp_path), "final": True}) + "\n"
    monkeypatch.setattr("sys.stdin", _io.StringIO(request))

    from transcribe import worker_loop
    with patch("transcribe.WhisperModel") as MockModel:
        MockModel.return_value.transcribe.return_value = (iter([]), MagicMock())
        worker_loop("large-v3")

    captured = capsys.readouterr()
    lines = [l for l in captured.out.strip().split("\n") if l]
    assert len(lines) == 2
    assert json.loads(lines[0]) == {"ready": True}
    result = json.loads(lines[1])
    assert result["status"] == "ok"
    assert "segments" in result


def test_worker_loop_returns_error_on_bad_json(tmp_path, capsys, monkeypatch):
    import io as _io
    monkeypatch.setattr("sys.stdin", _io.StringIO("not-json\n"))

    from transcribe import worker_loop
    with patch("transcribe.WhisperModel") as MockModel:
        MockModel.return_value.transcribe.return_value = (iter([]), MagicMock())
        worker_loop("large-v3")

    captured = capsys.readouterr()
    lines = [l for l in captured.out.strip().split("\n") if l]
    assert len(lines) == 2  # {"ready": true} + error line
    assert json.loads(lines[0]) == {"ready": True}
    err = json.loads(lines[1])
    assert err["status"] == "error"
