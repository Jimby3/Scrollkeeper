import io
import wave
from unittest.mock import MagicMock, patch

from transcriber import transcribe_users


def _wav_sink(user_ids: list[int], offsets: dict[int, float] | None = None) -> MagicMock:
    """Build a mock TimedSink with valid WAV data per user."""
    if offsets is None:
        offsets = {uid: 0.0 for uid in user_ids}

    def make_wav():
        buf = io.BytesIO()
        with wave.open(buf, "wb") as wf:
            wf.setnchannels(2)
            wf.setsampwidth(2)
            wf.setframerate(48000)
            wf.writeframes(b"\x00" * 9600)
        buf.seek(0)
        return buf

    sink = MagicMock()
    sink.user_ids = user_ids
    sink.offset_for.side_effect = lambda uid: offsets.get(uid, 0.0)
    sink.to_wav.side_effect = lambda uid: make_wav()
    return sink


def _mock_whisper(segments: list[dict]):
    mock_model = MagicMock()
    mock_model.transcribe.return_value = {"segments": segments}
    mock_load = MagicMock(return_value=mock_model)
    return mock_load


def test_returns_tuples_with_correct_fields():
    sink = _wav_sink([1])
    with patch("transcriber.whisper.load_model", _mock_whisper([{"start": 1.0, "text": "hello"}])):
        result = transcribe_users(sink, {1: "Alice"}, model_name="tiny")
    assert result == [(1.0, "Alice", "hello")]


def test_applies_user_offset_to_timestamps():
    sink = _wav_sink([2], offsets={2: 10.0})
    with patch("transcriber.whisper.load_model", _mock_whisper([{"start": 5.0, "text": "world"}])):
        result = transcribe_users(sink, {2: "Bob"}, model_name="tiny")
    assert result == [(15.0, "Bob", "world")]


def test_falls_back_to_user_id_string_when_name_missing():
    sink = _wav_sink([99])
    with patch("transcriber.whisper.load_model", _mock_whisper([{"start": 0.5, "text": "hi"}])):
        result = transcribe_users(sink, {}, model_name="tiny")
    assert result[0][1] == "User99"


def test_skips_user_on_whisper_error_continues_others():
    sink = _wav_sink([1, 2])
    mock_model = MagicMock()
    mock_model.transcribe.side_effect = [
        RuntimeError("OOM"),
        {"segments": [{"start": 0.0, "text": "survived"}]},
    ]
    with patch("transcriber.whisper.load_model", return_value=mock_model):
        result = transcribe_users(sink, {1: "Alice", 2: "Bob"}, model_name="tiny")
    assert len(result) == 1
    assert result[0][1] == "Bob"


def test_strips_whitespace_only_segments():
    sink = _wav_sink([1])
    with patch("transcriber.whisper.load_model", _mock_whisper([{"start": 0.0, "text": "   "}])):
        result = transcribe_users(sink, {1: "Alice"}, model_name="tiny")
    assert result == []


def test_temp_file_is_cleaned_up():
    sink = _wav_sink([1])
    with patch("transcriber.whisper.load_model", _mock_whisper([{"start": 0.0, "text": "hi"}])):
        with patch("transcriber.os.unlink") as mock_unlink:
            transcribe_users(sink, {1: "Alice"}, model_name="tiny")
    mock_unlink.assert_called_once()
    assert mock_unlink.call_args[0][0].endswith(".wav")
