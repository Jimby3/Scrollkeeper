#!/usr/bin/env python3
import argparse
import html as _html
import re
import time as _time
from pathlib import Path

import tomli
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

# ── Config ───────────────────────────────────────────────────────────────────

with open("config.toml", "rb") as _f:
    _cfg = tomli.load(_f)

TRANSCRIPTS_DIR = Path(_cfg.get("output_dir", "./transcripts"))

# ── App ──────────────────────────────────────────────────────────────────────

app = FastAPI()
app.mount("/static", StaticFiles(directory="web/static"), name="static")
templates = Jinja2Templates(directory="web/templates")

# Cache-busting query param for static assets — bumps whenever the process
# restarts (i.e. whenever a rebuild/redeploy happens), so browsers don't
# hold onto a stale style.css/wordblock.js across deploys.
STATIC_VERSION = str(int(_time.time()))
templates.env.globals["static_version"] = STATIC_VERSION

# ── Helpers ──────────────────────────────────────────────────────────────────

_LINE_RE = re.compile(r'^\[(.+?) (\d{2}:\d{2}:\d{2})\]: (.+)$')

_COLORS = [
    "#e05555",  # red
    "#e89438",  # orange
    "#78c050",  # lime
    "#30b8a8",  # teal
    "#5080e8",  # blue
    "#a050d8",  # purple
    "#e04898",  # pink
    "#50c890",  # mint
]


def speaker_color(name: str) -> str:
    return _COLORS[hash(name) % len(_COLORS)]


def parse_line(raw: str) -> dict | None:
    m = _LINE_RE.match(raw.strip())
    if not m:
        return None
    return {"speaker": m.group(1), "time": m.group(2), "text": m.group(3)}


def format_title(filename: str) -> str:
    stem = filename.removesuffix("_session.txt").removesuffix(".txt")
    # S##_YYYY-MM-DD or S##_Campaign_YYYY-MM-DD (daily with session number)
    m = re.match(r'^S(\d+)_(?:.+_)?(\d{4}-\d{2}-\d{2})$', stem)
    if m:
        return f"Session {int(m.group(1))}"
    # YYYY-MM-DD (legacy daily file)
    m = re.match(r'^(\d{4}-\d{2}-\d{2})$', stem)
    if m:
        return m.group(1)
    # YYYY-MM-DD[T_]HH-MM-SS (legacy per-session files — hidden from index)
    m = re.match(r'^(\d{4}-\d{2}-\d{2})[T_](\d{2})-(\d{2})', stem)
    if m:
        return f"{m.group(1)} {m.group(2)}:{m.group(3)}"
    return stem


def highlight(text: str, query: str) -> str:
    escaped = _html.escape(text)
    if not query:
        return escaped
    pattern = re.escape(_html.escape(query.strip()))
    return re.sub(f'({pattern})', r'<mark>\1</mark>', escaped, flags=re.IGNORECASE)


_DAILY_RE = re.compile(r'^\d{4}-\d{2}-\d{2}\.txt$')
_SESSION_DAILY_RE = re.compile(r'^S\d+_.*\d{4}-\d{2}-\d{2}\.txt$')

_STOPWORDS = {
    'the','a','an','is','are','was','were','i','you','we','they','it',
    'in','on','at','to','of','and','or','but','so','that','this','have',
    'had','do','did','be','been','with','for','not','no','yes','just',
    'like','got','get','go','went','said','know','think','really','well',
    'oh','yeah','okay','ok','my','your','his','her','its','our','their',
    'me','him','us','them','what','when','where','who','how','why','which',
    'if','then','than','as','up','out','about','from','into','through',
    'by','would','could','should','will','can','may','might','shall',
    'must','all','some','any','more','most','other','there','here','he',
    'she','also','back','over','after','before','around','still','too',
    'very','much','many','now','even','only','down','off','right','left',
    'come','came','see','look','make','made','say','let','take','time',
    'one','two','three','first','last','new','old','great','good','bad',
    'big','small','long','little','own','same','different','each','every',
    'both','few','such','ve','re','ll','d','s','t','m','don','doesn',
    'didn','isn','aren','wasn','weren','won','couldn','shouldn','wouldn',
    'um','uh','like','so','just','actually','basically','literally',
}

_WORD_RE = re.compile(r"[a-z]+(?:'[a-z]+)?")


def compute_stats(files: list) -> dict:
    from collections import defaultdict
    word_counts: dict = defaultdict(lambda: {"total": 0, "by_speaker": defaultdict(int), "by_session": defaultdict(int)})
    speakers: dict = defaultdict(lambda: {"lines": 0, "words": 0, "sessions": set(), "color": ""})
    sessions = []

    for f in files:
        try:
            lines = Path(f).read_text(encoding="utf-8").splitlines()
        except OSError:
            continue
        session_filename = Path(f).name
        session_lines = 0
        for line in lines:
            p = parse_line(line)
            if not p:
                continue
            session_lines += 1
            name = p["speaker"]
            speakers[name]["lines"] += 1
            speakers[name]["sessions"].add(str(f))
            speakers[name]["color"] = speaker_color(name)
            words = _WORD_RE.findall(p["text"].lower())
            speakers[name]["words"] += len(words)
            for w in words:
                word_counts[w]["total"] += 1
                word_counts[w]["by_speaker"][name] += 1
                word_counts[w]["by_session"][session_filename] += 1
        sessions.append({
            "filename": session_filename,
            "title": format_title(session_filename),
            "lines": session_lines,
            "mtime": Path(f).stat().st_mtime if Path(f).exists() else 0,
        })

    sessions.sort(key=lambda s: s["mtime"])

    all_words = sorted(word_counts.items(), key=lambda x: x[1]["total"], reverse=True)
    word_counts_out = {
        w: {"total": d["total"], "by_speaker": dict(d["by_speaker"]), "by_session": dict(d["by_session"])}
        for w, d in all_words
    }

    speakers_out = {
        name: {
            "lines": d["lines"],
            "words": d["words"],
            "sessions": len(d["sessions"]),
            "color": d["color"],
        }
        for name, d in sorted(speakers.items(), key=lambda x: x[1]["lines"], reverse=True)
    }

    return {
        "word_counts": word_counts_out,
        "speakers": speakers_out,
        "sessions": sessions,
        "totals": {
            "sessions": len(sessions),
            "lines": sum(s["lines"] for s in sessions),
            "speakers": len(speakers_out),
        },
    }


def build_context(scope: str, transcripts_dir: Path = None, max_chars: int = 100_000) -> str:
    tdir = transcripts_dir if transcripts_dir is not None else TRANSCRIPTS_DIR
    if not tdir.exists():
        return ""

    if scope == "all":
        files = sorted(
            (f for f in tdir.iterdir() if _is_session(f)),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
    else:
        safe = Path(scope).name
        f = tdir / safe
        if not f.exists() or not _is_session(f):
            return ""
        files = [f]

    parts = []
    total_chars = 0
    dropped = 0

    for f in files:
        try:
            text = f.read_text(encoding="utf-8")
        except OSError:
            continue
        entry = f"=== Session: {format_title(f.name)} ({f.name}) ===\n{text}\n"
        if total_chars + len(entry) > max_chars:
            dropped += 1
            continue
        parts.append(entry)
        total_chars += len(entry)

    context = "\n".join(parts)
    if dropped:
        context = (
            f"[Context limited to {len(parts)} most recent session(s) — "
            f"{dropped} older session(s) omitted due to length]\n\n" + context
        )
    return context


def _is_session(f: Path) -> bool:
    if f.name.startswith('.'):
        return False
    if bool(_SESSION_DAILY_RE.match(f.name)) or bool(_DAILY_RE.match(f.name)):
        return True
    # Only show _session.txt files if no daily file exists for that date
    if f.name.endswith("_session.txt"):
        date = re.search(r'(\d{4}-\d{2}-\d{2})', f.name)
        if date:
            has_daily = any(
                bool(_SESSION_DAILY_RE.match(p.name)) and date.group(1) in p.name
                for p in f.parent.iterdir()
            )
            return not has_daily
    return False


def get_sessions() -> list[dict]:
    if not TRANSCRIPTS_DIR.exists():
        return []
    files = sorted(
        (f for f in TRANSCRIPTS_DIR.iterdir() if _is_session(f)),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    return [
        {
            "filename": f.name,
            "title": format_title(f.name),
            "has_summary": (f.parent / f"{f.stem}.summary.txt").exists(),
        }
        for f in files
    ]


def search_transcripts(query: str, sort: str = "best") -> list[dict]:
    q = query.lower().strip()
    if not q or not TRANSCRIPTS_DIR.exists():
        return []
    results = []
    for f in TRANSCRIPTS_DIR.iterdir():
        if not _is_session(f):
            continue
        try:
            lines = f.read_text(encoding="utf-8").splitlines()
        except OSError:
            continue
        hits = []
        for i, line in enumerate(lines):
            if q in line.lower():
                ctx_start = max(0, i - 2)
                hits.append({
                    "line_num": i,
                    "context": lines[ctx_start: i + 3],
                    "match_idx": i - ctx_start,
                })
        if hits:
            results.append({
                "filename": f.name,
                "title": format_title(f.name),
                "hits": hits,
                "mtime": f.stat().st_mtime,
            })
    if sort == "newest":
        results.sort(key=lambda r: r["mtime"], reverse=True)
    elif sort == "oldest":
        results.sort(key=lambda r: r["mtime"])
    else:
        results.sort(key=lambda r: len(r["hits"]), reverse=True)
    return results


# ── Routes ───────────────────────────────────────────────────────────────────

@app.get("/", response_class=HTMLResponse)
async def index(request: Request):
    return templates.TemplateResponse(request, "index.html", {
        "sessions": get_sessions(),
    })


@app.get("/search", response_class=HTMLResponse)
async def search(request: Request, q: str = "", sort: str = "best"):
    if not q.strip():
        return templates.TemplateResponse(request, "_session_list.html", {
            "sessions": get_sessions(),
        })
    return templates.TemplateResponse(request, "_results.html", {
        "results": search_transcripts(q, sort),
        "query": q,
    })


@app.get("/session/{filename}", response_class=HTMLResponse)
async def session_view(request: Request, filename: str):
    safe = Path(filename).name
    path = TRANSCRIPTS_DIR / safe
    if not path.exists() or not _is_session(path):
        return HTMLResponse("Not found", status_code=404)
    lines = path.read_text(encoding="utf-8").splitlines()
    parsed_lines = [{"num": i, "raw": ln, "parsed": parse_line(ln)} for i, ln in enumerate(lines)]
    # Unique speakers: color + line count
    speakers: dict[str, dict] = {}
    first_time = last_time = None
    for item in parsed_lines:
        p = item["parsed"]
        if not p:
            continue
        name = p["speaker"]
        if name not in speakers:
            speakers[name] = {"color": speaker_color(name), "count": 0}
        speakers[name]["count"] += 1
        if first_time is None:
            first_time = p["time"]
        last_time = p["time"]
    total_lines = sum(s["count"] for s in speakers.values())
    summary_path = path.parent / f"{path.stem}.summary.txt"
    summary = summary_path.read_text(encoding="utf-8").strip() if summary_path.exists() else None
    return templates.TemplateResponse(request, "session.html", {
        "filename": safe,
        "title": format_title(safe),
        "lines": parsed_lines,
        "speakers": speakers,
        "stats": {
            "lines": total_lines,
            "speakers": len(speakers),
            "start": first_time,
            "end": last_time,
        },
        "summary": summary,
        "sessions_for_scope": get_sessions(),
        "session_filename": safe,
    })


@app.get("/stats", response_class=HTMLResponse)
async def stats_view(request: Request, session: str = "all"):
    import json as _json
    selected_session = "all"
    if session != "all":
        safe = Path(session).name
        candidate = TRANSCRIPTS_DIR / safe
        if candidate.exists() and _is_session(candidate):
            selected_session = safe

    if selected_session != "all":
        files = [TRANSCRIPTS_DIR / selected_session]
    else:
        files = sorted(
            (f for f in TRANSCRIPTS_DIR.iterdir() if _is_session(f)),
            key=lambda p: p.stat().st_mtime,
        ) if TRANSCRIPTS_DIR.exists() else []

    stats = compute_stats(files)
    session_titles = {s["filename"]: s["title"] for s in stats["sessions"]}
    return templates.TemplateResponse(request, "stats.html", {
        "stats": stats,
        "word_counts_json": _json.dumps(stats["word_counts"]),
        "speakers_json": _json.dumps(stats["speakers"]),
        "session_titles_json": _json.dumps(session_titles),
        "stopwords_json": _json.dumps(list(_STOPWORDS)),
        "_colors_json": _json.dumps(_COLORS),
        "sessions_for_scope": get_sessions(),
        "selected_session": selected_session,
    })


@app.post("/ask", response_class=HTMLResponse)
async def ask(request: Request):
    import subprocess
    form = await request.form()
    question = str(form.get("question", "")).strip()
    scope = str(form.get("scope", "all"))

    if not question:
        return HTMLResponse('<p class="ask-error">Please enter a question.</p>')

    context = build_context(scope)
    if not context:
        return HTMLResponse('<p class="ask-error">No transcripts available for that scope.</p>')

    prompt = (
        f"{context}\n\n"
        f"Answer this question about the transcript(s): {question}"
    )

    try:
        result = subprocess.run(
            ["claude", "--permissive-prompt", "-p", prompt],
            capture_output=True, text=True, timeout=60,
        )
        answer = result.stdout.strip() or result.stderr.strip() or "No response received."
    except FileNotFoundError:
        answer = "Claude CLI not available on this server."
    except subprocess.TimeoutExpired:
        answer = "Request timed out. Try a more specific question or narrower scope."

    safe_answer = _html.escape(answer).replace("\n", "<br>")
    return HTMLResponse(f'<div class="ask-answer">{safe_answer}</div>')


from urllib.parse import quote as _url_quote
templates.env.globals.update(speaker_color=speaker_color, highlight=highlight)
templates.env.filters["urlencode"] = lambda s: _url_quote(str(s), safe="")

# ── Entry point ───────────────────────────────────────────────────────────────

if __name__ == "__main__":
    import uvicorn
    parser = argparse.ArgumentParser(description="Scrollkeeper web UI")
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--host", default="0.0.0.0")
    args = parser.parse_args()
    uvicorn.run(app, host=args.host, port=args.port)
