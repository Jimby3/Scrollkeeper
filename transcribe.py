#!/usr/bin/env python3
import argparse
import io
import json
import logging
import os
import sys
import tempfile
import threading
import wave
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from faster_whisper import WhisperModel

from datetime import datetime

from merger import overwrite_segments, words_to_utterances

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
MIN_CHUNK_BYTES = BYTES_PER_SECOND * 5  # skip chunks < 5 s

_model: WhisperModel | None = None
_model_lock = threading.Lock()


def _get_model(model_name: str, device: str = "cpu", num_workers: int = 1) -> WhisperModel:
    global _model
    if _model is None:
        log.info("Loading Whisper model '%s' on %s…", model_name, device)
        _model = WhisperModel(model_name, device=device, compute_type="int8", num_workers=num_workers)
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
    return {"offsets": {}, "segments": [], "last_ts": None}


def save_state(session_dir: Path, state: dict) -> None:
    (session_dir / "state.json").write_text(json.dumps(state, indent=2))



def _trim_pcm(pcm_path: Path, trim_to: int) -> None:
    if trim_to <= 0:
        return
    try:
        with open(pcm_path, "r+b") as f:
            f.seek(trim_to)
            leftover = f.read()
            f.seek(0)
            if leftover:
                f.write(leftover)
            f.truncate(len(leftover))
    except OSError as e:
        log.warning("Could not trim %s: %s", pcm_path, e)


def transcribe_user(
    user: dict,
    session_dir: Path,
    model: WhisperModel,
    from_byte: int,
    final: bool,
    initial_prompt: str | None = None,
    pcm_base_bytes: int = 0,
) -> tuple[str, int, list[tuple[float, str, str]], int]:
    """Transcribe one user's pending PCM audio.

    Returns (user_id, new_byte_offset, words, trimmed_bytes) where words is a
    list of (absolute_time_secs, username, word_text) tuples and trimmed_bytes
    is how many bytes were removed from the front of the PCM file (non-final only).
    """
    user_id = str(user["user_id"])
    username = user["username"]
    session_offset: float = user["session_offset"]

    pcm_path = session_dir / f"{user_id}.pcm"
    if not pcm_path.exists():
        return user_id, 0, [], 0

    pcm_data = pcm_path.read_bytes()
    available = len(pcm_data) - from_byte

    if available <= 0:
        return user_id, from_byte, [], 0
    if available < MIN_CHUNK_BYTES and not final:
        return user_id, from_byte, [], 0

    chunk = pcm_data[from_byte:]
    processed_to = len(pcm_data)

    wav_bytes = pcm_to_wav(chunk)
    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as f:
        f.write(wav_bytes)
        tmp_path = f.name

    words: list[tuple[float, str, str]] = []
    try:
        with _model_lock:
            segments, _ = model.transcribe(
                tmp_path,
                language="en",
                beam_size=5,
                word_timestamps=True,
                initial_prompt=initial_prompt,
                condition_on_previous_text=False,
                no_repeat_ngram_size=5,
                vad_filter=True,
                vad_parameters={"min_silence_duration_ms": 500},
            )
        # pcm_base_bytes tracks how many bytes were trimmed from the front of the
        # PCM file in previous batches, so timestamps stay anchored to session start.
        time_offset = byte_offset_to_time(session_offset, pcm_base_bytes + from_byte)
        chunk_secs = available / BYTES_PER_SECOND
        word_count = 0
        for seg in segments:
            if seg.no_speech_prob > 0.6:
                continue
            if seg.compression_ratio > 2.4:
                continue
            for w in seg.words:
                word = w.word.strip()
                if word:
                    words.append((w.start + time_offset, username, word))
                    word_count += 1
        log.info("Transcribed %s — %.1fs chunk, %d word(s)", username, chunk_secs, word_count)
        if not final:
            _trim_pcm(pcm_path, processed_to)
            return user_id, 0, words, processed_to
        else:
            return user_id, processed_to, words, 0
    except Exception as e:
        log.warning("Whisper failed for %s: %s", username, e)
        return user_id, processed_to, words, 0
    finally:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass


def run(session_dir: Path, model_name: str, final: bool = False,
        device: str = "cpu", initial_prompt: str | None = None) -> int:
    manifest = load_manifest(session_dir)
    state = load_state(session_dir)
    model = _get_model(model_name, device=device)
    start_ms = manifest.get("start_ms")
    session_start = datetime.fromtimestamp(start_ms / 1000) if start_ms else None
    all_words: list[tuple[float, str, str]] = []

    pcm_base_offsets: dict = state.get("pcm_base_offsets", {})
    futures: dict = {}
    with ThreadPoolExecutor(max_workers=max(len(manifest["users"]), 1)) as executor:
        for user in manifest["users"]:
            user_id = str(user["user_id"])
            from_byte = state["offsets"].get(user_id, 0)
            pcm_base = pcm_base_offsets.get(user_id, 0)
            fut = executor.submit(
                transcribe_user, user, session_dir, model, from_byte, final, initial_prompt, pcm_base
            )
            futures[fut] = user.get("username", user_id)

    for fut in as_completed(futures):
        try:
            uid, new_offset, words, trimmed = fut.result()
            state["offsets"][uid] = new_offset
            if trimmed:
                pcm_base_offsets[uid] = pcm_base_offsets.get(uid, 0) + trimmed
            all_words.extend(words)
        except Exception as e:
            log.warning("transcribe_user raised for %s: %s", futures[fut], e)

    state["pcm_base_offsets"] = pcm_base_offsets

    new_segments = words_to_utterances(all_words)
    state["segments"] = state["segments"] + new_segments

    transcript_path = Path(manifest["transcript_path"])
    overwrite_segments(state["segments"], transcript_path, session_start=session_start)
    save_state(session_dir, state)
    log.info("Transcript (+%d segments) → %s", len(new_segments), transcript_path)
    return len(new_segments)


def worker_loop(model_name: str, device: str = "cpu", num_workers: int = 6) -> None:
    model = _get_model(model_name, device=device, num_workers=num_workers)
    print(json.dumps({"ready": True}), flush=True)
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError as e:
            print(json.dumps({"status": "error", "message": f"invalid JSON: {e}"}), flush=True)
            continue
        session_dir = Path(msg["session_dir"])
        final = bool(msg.get("final", False))
        try:
            n = run(session_dir, model_name=model_name, final=final, device=device)
            print(json.dumps({"status": "ok", "segments": n}), flush=True)
        except Exception as e:
            log.error("run() failed: %s", e)
            print(json.dumps({"status": "error", "message": str(e)}), flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description="Transcribe a recording session directory")
    parser.add_argument(
        "session_dir",
        nargs="?",
        help="Path to session directory (omit when using --worker)",
    )
    parser.add_argument("--final", action="store_true")
    parser.add_argument("--model", default="large-v3-turbo")
    parser.add_argument("--device", default="cpu")
    parser.add_argument("--initial-prompt", default=None, dest="initial_prompt",
                        help="Vocabulary hint: character names, place names, spell names")
    parser.add_argument(
        "--num-workers",
        type=int,
        default=6,
        dest="num_workers",
        help="Number of concurrent Whisper workers (default: 6)",
    )
    parser.add_argument(
        "--worker",
        action="store_true",
        help="Run as persistent worker: read JSON requests from stdin, write acks to stdout",
    )
    args = parser.parse_args()

    if args.worker:
        worker_loop(args.model, device=args.device, num_workers=args.num_workers)
    else:
        if not args.session_dir:
            parser.error("session_dir is required unless --worker is specified")
        run(Path(args.session_dir), model_name=args.model, final=args.final, device=args.device,
            initial_prompt=args.initial_prompt)


if __name__ == "__main__":
    main()
