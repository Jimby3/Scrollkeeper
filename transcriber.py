import os
import tempfile

import whisper

from recorder import TimedSink


def transcribe_users(
    sink: TimedSink,
    username_map: dict[int, str],
    model_name: str = "medium",
) -> list[tuple[float, str, str]]:
    model = whisper.load_model(model_name)
    segments: list[tuple[float, str, str]] = []

    for user_id in sink.user_ids:
        username = username_map.get(user_id, f"User{user_id}")
        offset = sink.offset_for(user_id)
        wav_bytes = sink.to_wav(user_id)

        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as f:
            tmp_path = f.name
            f.write(wav_bytes.read())

        try:
            result = model.transcribe(tmp_path)
            for seg in result["segments"]:
                text = seg["text"].strip()
                if text:
                    segments.append((seg["start"] + offset, username, text))
        except Exception as e:
            print(f"[WARN] Whisper failed for {username}: {e}")
        finally:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass

    return segments
