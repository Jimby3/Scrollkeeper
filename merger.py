from datetime import datetime
from pathlib import Path


def format_timestamp(seconds: float) -> str:
    total = int(seconds)
    h = total // 3600
    m = (total % 3600) // 60
    s = total % 60
    return f"{h:02d}:{m:02d}:{s:02d}"


def merge_and_write(
    segments: list[tuple[float, str, str]],
    output_dir: str,
) -> Path:
    Path(output_dir).mkdir(parents=True, exist_ok=True)
    filename = datetime.now().strftime("%Y-%m-%d_%H-%M-%S") + "_session.txt"
    path = Path(output_dir) / filename

    sorted_segs = sorted(segments, key=lambda x: x[0])
    with open(path, "w", encoding="utf-8") as f:
        for ts, username, text in sorted_segs:
            f.write(f"[{username} {format_timestamp(ts)}]: {text}\n")

    return path
