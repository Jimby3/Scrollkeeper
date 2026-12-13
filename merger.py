from datetime import datetime, timedelta
from pathlib import Path


def format_timestamp(seconds: float) -> str:
    total = int(seconds)
    h = total // 3600
    m = (total % 3600) // 60
    s = total % 60
    return f"{h:02d}:{m:02d}:{s:02d}"


def words_to_utterances(
    words: list[tuple[float, str, str]], gap_secs: float = 2.0
) -> list[tuple[float, str, str]]:
    """Group word tokens into utterance lines, per speaker, then sort by time.

    Groups each speaker's words independently so simultaneous speech from
    multiple speakers doesn't cause word-level interleaving in the output.
    New utterance starts when the gap between a speaker's consecutive words
    exceeds gap_secs.
    """
    if not words:
        return []

    by_speaker: dict[str, list[tuple[float, str]]] = {}
    for ts, speaker, word in words:
        by_speaker.setdefault(speaker, []).append((ts, word))

    utterances: list[tuple[float, str, str]] = []
    for speaker, sw in by_speaker.items():
        sw.sort(key=lambda x: x[0])
        cur_ts, cur_text = sw[0]
        cur_end = cur_ts
        for ts, word in sw[1:]:
            if ts - cur_end <= gap_secs:
                cur_text += " " + word
                cur_end = ts
            else:
                utterances.append((cur_ts, speaker, cur_text))
                cur_ts, cur_text, cur_end = ts, word, ts
        utterances.append((cur_ts, speaker, cur_text))

    return sorted(utterances, key=lambda x: x[0])


def _merge_consecutive(
    segments: list[tuple[float, str, str]], gap_secs: float = 8.0
) -> list[tuple[float, str, str]]:
    """Merge consecutive same-speaker segments that are close in time.

    Skips merge if another speaker has a segment between the two same-speaker
    segments (interjection detection).
    """
    if not segments:
        return []
    merged = [list(segments[0])]
    for i in range(1, len(segments)):
        ts, speaker, text = segments[i]
        prev = merged[-1]
        if speaker == prev[1] and ts - prev[0] <= gap_secs:
            has_interjection = any(
                other_ts > prev[0] and other_ts <= ts and other_speaker != speaker
                for other_ts, other_speaker, _ in segments
            )
            if not has_interjection:
                prev[2] += " " + text
                continue
        merged.append([ts, speaker, text])
    return [tuple(s) for s in merged]


def _write_sorted(
    segments: list[tuple[float, str, str]],
    path: Path,
    session_start: datetime | None = None,
    marker_interval: float = 300.0,
) -> None:
    # segments are already utterances — sort and merge without re-grouping
    merged = _merge_consecutive(sorted(segments, key=lambda x: x[0]))
    if path.exists() and path.stat().st_size > 0:
        path.with_suffix(".bak").write_bytes(path.read_bytes())
    prev_ts: float | None = None
    with open(path, "w", encoding="utf-8") as f:
        for ts, username, text in merged:
            if session_start is not None:
                start = prev_ts if prev_ts is not None else 0.0
                next_marker = (int(start / marker_interval) + 1) * marker_interval
                in_break = (ts - start) >= marker_interval
                while next_marker < ts:
                    wall = session_start + timedelta(seconds=next_marker)
                    suffix = " — break" if in_break else ""
                    f.write(f"[{wall.strftime('%H:%M')}{suffix}]\n")
                    next_marker += marker_interval
            ts_str = (session_start + timedelta(seconds=ts)).strftime('%H:%M:%S') if session_start else format_timestamp(ts)
            f.write(f"[{username} {ts_str}]: {text}\n")
            prev_ts = ts


def merge_and_write(
    segments: list[tuple[float, str, str]],
    output_dir: str,
) -> Path:
    Path(output_dir).mkdir(parents=True, exist_ok=True)
    filename = datetime.now().strftime("%Y-%m-%d") + ".txt"
    path = Path(output_dir) / filename
    _write_sorted(segments, path)
    return path


def overwrite_segments(
    segments: list[tuple[float, str, str]],
    path: Path,
    session_start: datetime | None = None,
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    _write_sorted(segments, path, session_start=session_start)


def append_segments(
    segments: list[tuple[float, str, str]],
    path: Path,
    session_start: datetime | None = None,
    marker_interval: float = 300.0,
    last_ts: float | None = None,
) -> float | None:
    """Append segments to path. Returns last timestamp written (for cross-batch gap detection).

    When session_start is provided, inserts a wall-clock time marker every
    marker_interval seconds. Markers during a silence gap are labelled '— break'.
    """
    if not segments:
        return last_ts
    path.parent.mkdir(parents=True, exist_ok=True)
    sorted_segs = sorted(segments, key=lambda x: x[0])
    merged = _merge_consecutive(sorted_segs)
    prev_ts = last_ts
    with open(path, "a", encoding="utf-8") as f:
        for ts, username, text in merged:
            if session_start is not None:
                start = prev_ts if prev_ts is not None else 0.0
                next_marker = (int(start / marker_interval) + 1) * marker_interval
                in_break = (ts - start) >= marker_interval
                while next_marker < ts:
                    wall = session_start + timedelta(seconds=next_marker)
                    suffix = " — break" if in_break else ""
                    f.write(f"[{wall.strftime('%H:%M')}{suffix}]\n")
                    next_marker += marker_interval
            ts_str = (session_start + timedelta(seconds=ts)).strftime('%H:%M:%S') if session_start else format_timestamp(ts)
            f.write(f"[{username} {ts_str}]: {text}\n")
            prev_ts = ts
    return prev_ts
