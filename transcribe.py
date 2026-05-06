#!/usr/bin/env python3
import argparse
import io
import json
import logging
import os
import tempfile
import wave
from pathlib import Path

from faster_whisper import WhisperModel

from merger import overwrite_segments

log = logging.getLogger("transcribe")
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)-5s %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)

SAMPLE_RATE = 48000
CHANNELS = 2
SAMPLE_WIDTH = 2
BYTES_PER_SECOND = SAMPLE_RATE * CHANNELS * SAMPLE_WIDTH
MIN_CHUNK_BYTES = BYTES_PER_SECOND * 2  # skip chunks < 2 s

_model: WhisperModel | None = None


def _get_model(model_name: str) -> WhisperModel:
    global _model
    if _model is None:
        log.info("Loading Whisper model '%s'…", model_name)
        _model = WhisperModel(model_name, device="cpu", compute_type="int8")
    return _model


def pcm_to_wav(pcm_bytes: bytes) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(CHANNELS)
        wf.setsampwidth(SAMPLE_WIDTH)
        wf.setframerate(SAMPLE_RATE)
        wf.writeframes(pcm_bytes)
    buf.seek(0)
    return buf.read()


def byte_offset_to_time(session_offset: float, from_byte: int) -> float:
    return session_offset + from_byte / BYTES_PER_SECOND


def load_manifest(session_dir: Path) -> dict:
    return json.loads((session_dir / "manifest.json").read_text())


def load_state(session_dir: Path) -> dict:
    p = session_dir / "state.json"
    if p.exists():
        return json.loads(p.read_text())
    return {"offsets": {}, "segments": []}


def save_state(session_dir: Path, state: dict) -> None:
    (session_dir / "state.json").write_text(json.dumps(state, indent=2))


def run(session_dir: Path, model_name: str, final: bool = False) -> None:
    manifest = load_manifest(session_dir)
    state = load_state(session_dir)
    model = _get_model(model_name)
    new_segments: list[tuple[float, str, str]] = []

    for user in manifest["users"]:
        user_id = str(user["user_id"])
        username = user["username"]
        session_offset: float = user["session_offset"]

        pcm_path = session_dir / f"{user_id}.pcm"
        if not pcm_path.exists():
            continue

        pcm_data = pcm_path.read_bytes()
        from_byte = state["offsets"].get(user_id, 0)
        available = len(pcm_data) - from_byte

        if available <= 0:
            continue
        if available < MIN_CHUNK_BYTES and not final:
            continue

        chunk = pcm_data[from_byte:]
        state["offsets"][user_id] = len(pcm_data)

        wav_bytes = pcm_to_wav(chunk)
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as f:
            f.write(wav_bytes)
            tmp_path = f.name

        try:
            segments, _ = model.transcribe(tmp_path, language="en", beam_size=5)
            time_offset = byte_offset_to_time(session_offset, from_byte)
            chunk_secs = available / BYTES_PER_SECOND
            for seg in segments:
                text = seg.text.strip()
                if text:
                    new_segments.append((seg.start + time_offset, username, text))
            log.info(
                "Transcribed %s — %.1fs chunk, %d new line(s)",
                username,
                chunk_secs,
                sum(1 for s in new_segments if s[1] == username),
            )
        except Exception as e:
            log.warning("Whisper failed for %s: %s", username, e)
        finally:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass

    all_segments = state["segments"] + new_segments
    state["segments"] = all_segments
    save_state(session_dir, state)

    transcript_path = Path(manifest["transcript_path"])
    overwrite_segments(all_segments, transcript_path)
    log.info("Transcript → %s (%d lines)", transcript_path, len(all_segments))


def main() -> None:
    parser = argparse.ArgumentParser(description="Transcribe a recording session directory")
    parser.add_argument("session_dir", help="Path to session directory containing manifest.json")
    parser.add_argument(
        "--final",
        action="store_true",
        help="Final pass: process all remaining audio regardless of chunk size",
    )
    parser.add_argument("--model", default="large-v3", help="Whisper model name")
    args = parser.parse_args()
    run(Path(args.session_dir), model_name=args.model, final=args.final)


if __name__ == "__main__":
    main()
