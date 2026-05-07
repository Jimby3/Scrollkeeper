# Stats Page & Claude Q&A Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a `/stats` global stats page with word visualization (cloud/ranked/speaker grid), speaker leaderboard, session activity chart, and a Claude Q&A panel; extend session pages with a collapsible Stats & Insights section.

**Architecture:** All word computation is pure Python added to `web.py`. Three word viz modes (cloud, ranked list, speaker grid) are toggled client-side from a single JSON blob embedded in the page — no extra requests. The `/ask` POST route runs `claude --permissive-prompt -p` as a subprocess with transcript context, identical pattern to existing summary generation.

**Tech Stack:** FastAPI, Jinja2, HTMX, Python stdlib only (no new dependencies)

**Spec:** `docs/superpowers/specs/2026-05-06-stats-page-design.md`

---

## File Map

| File | Change |
|---|---|
| `web.py` | Add `_STOPWORDS`, `_WORD_RE`, `compute_stats()`, `build_context()`, `/stats` GET route, `/ask` POST route; extend `/session/{filename}` to pass per-session stats |
| `web/templates/stats.html` | New — global stats page (header strip, word viz, speaker leaderboard, activity chart, Ask Claude panel) |
| `web/templates/session.html` | Add collapsible `<details>` Stats & Insights block below AI Summary |
| `web/static/style.css` | Styles for stat chips, word cloud, ranked list, speaker grid, activity bars, Q&A panel |
| `tests/test_web.py` | New — tests for `compute_stats()`, `build_context()`, `/stats`, `/ask` routes |

---

## Task 1: Stats computation helpers

**Files:**
- Modify: `web.py`
- Create: `tests/test_web.py`

- [ ] **Step 1: Create test file with failing tests for `compute_stats`**

```python
# tests/test_web.py
import json
from pathlib import Path
import pytest
from fastapi.testclient import TestClient


def make_transcript(tmp_path, name, lines):
    f = tmp_path / name
    f.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return f


def test_compute_stats_word_counts(tmp_path):
    from web import compute_stats
    f = make_transcript(tmp_path, "2026-01-01_session.txt", [
        "[Alice 10:00:00]: the dragon attacks",
        "[Bob 10:00:01]: I cast fireball",
    ])
    result = compute_stats([f])
    assert result["word_counts"]["dragon"]["total"] == 1
    assert result["word_counts"]["dragon"]["by_speaker"]["Alice"] == 1
    assert result["word_counts"]["fireball"]["total"] == 1
    assert result["word_counts"]["fireball"]["by_speaker"]["Bob"] == 1


def test_compute_stats_speakers(tmp_path):
    from web import compute_stats
    f = make_transcript(tmp_path, "2026-01-01_session.txt", [
        "[Alice 10:00:00]: hello world",
        "[Alice 10:00:01]: more words",
        "[Bob 10:00:02]: hi there",
    ])
    result = compute_stats([f])
    assert result["speakers"]["Alice"]["lines"] == 2
    assert result["speakers"]["Bob"]["lines"] == 1
    assert result["totals"]["lines"] == 3
    assert result["totals"]["speakers"] == 2


def test_compute_stats_top_100_limit(tmp_path):
    from web import compute_stats
    lines = [f"[Alice 10:00:00]: uniqueword{i}" for i in range(200)]
    f = make_transcript(tmp_path, "2026-01-01_session.txt", lines)
    result = compute_stats([f])
    assert len(result["word_counts"]) <= 100


def test_compute_stats_skips_unreadable(tmp_path):
    from web import compute_stats
    missing = tmp_path / "ghost_session.txt"
    result = compute_stats([missing])
    assert result["totals"]["lines"] == 0


def test_compute_stats_multiple_sessions(tmp_path):
    from web import compute_stats
    f1 = make_transcript(tmp_path, "2026-01-01_session.txt", ["[Alice 10:00:00]: sword"])
    f2 = make_transcript(tmp_path, "2026-01-02_session.txt", ["[Alice 10:00:00]: sword"])
    result = compute_stats([f1, f2])
    assert result["word_counts"]["sword"]["total"] == 2
    assert result["speakers"]["Alice"]["sessions"] == 2
```

- [ ] **Step 2: Run tests to confirm they fail**

```bash
cd /home/jimby/discord-transcriber && python -m pytest tests/test_web.py -v 2>&1 | head -30
```

Expected: `ImportError` or `AttributeError: module 'web' has no attribute 'compute_stats'`

- [ ] **Step 3: Add `_STOPWORDS`, `_WORD_RE`, and `compute_stats()` to `web.py`**

Add after the `_DAILY_RE` line (around line 72):

```python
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
    word_counts: dict = defaultdict(lambda: {"total": 0, "by_speaker": defaultdict(int)})
    speakers: dict = defaultdict(lambda: {"lines": 0, "words": 0, "sessions": set(), "color": ""})
    sessions = []

    for f in files:
        try:
            lines = Path(f).read_text(encoding="utf-8").splitlines()
        except OSError:
            continue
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
        sessions.append({
            "filename": Path(f).name,
            "title": format_title(Path(f).name),
            "lines": session_lines,
            "mtime": Path(f).stat().st_mtime if Path(f).exists() else 0,
        })

    sessions.sort(key=lambda s: s["mtime"])

    top_words = sorted(word_counts.items(), key=lambda x: x[1]["total"], reverse=True)[:100]
    word_counts_out = {
        w: {"total": d["total"], "by_speaker": dict(d["by_speaker"])}
        for w, d in top_words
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
```

- [ ] **Step 4: Run tests — compute_stats tests should pass**

```bash
python -m pytest tests/test_web.py -k "compute_stats" -v
```

Expected: all 5 `test_compute_stats_*` tests PASS

- [ ] **Step 5: Add `build_context()` to `web.py`** (after `compute_stats`)

```python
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
```

- [ ] **Step 6: Add `build_context` tests to `tests/test_web.py`**

```python
def test_build_context_single_session(tmp_path):
    from web import build_context
    f = make_transcript(tmp_path, "2026-01-01_session.txt", [
        "[Alice 10:00:00]: hello world",
    ])
    result = build_context("2026-01-01_session.txt", transcripts_dir=tmp_path)
    assert "hello world" in result
    assert "2026-01-01_session.txt" in result


def test_build_context_all(tmp_path):
    from web import build_context
    make_transcript(tmp_path, "2026-01-01_session.txt", ["[Alice 10:00:00]: first"])
    make_transcript(tmp_path, "2026-01-02_session.txt", ["[Bob 10:00:00]: second"])
    result = build_context("all", transcripts_dir=tmp_path)
    assert "first" in result
    assert "second" in result


def test_build_context_truncation(tmp_path):
    from web import build_context
    # Two sessions, tight max_chars so only one fits
    make_transcript(tmp_path, "2026-01-01_session.txt", ["[Alice 10:00:00]: " + "x" * 400])
    make_transcript(tmp_path, "2026-01-02_session.txt", ["[Bob 10:00:00]: " + "y" * 400])
    result = build_context("all", transcripts_dir=tmp_path, max_chars=500)
    assert "omitted due to length" in result


def test_build_context_missing_file(tmp_path):
    from web import build_context
    result = build_context("ghost_session.txt", transcripts_dir=tmp_path)
    assert result == ""
```

- [ ] **Step 7: Run all tests**

```bash
python -m pytest tests/test_web.py -v
```

Expected: all 9 tests PASS

- [ ] **Step 8: Commit**

```bash
git add web.py tests/test_web.py
git commit -m "feat: add compute_stats and build_context helpers"
```

---

## Task 2: `/stats` route + template skeleton

**Files:**
- Modify: `web.py`
- Create: `web/templates/stats.html`
- Modify: `tests/test_web.py`

- [ ] **Step 1: Add failing route test**

Add to `tests/test_web.py`:

```python
def test_stats_route_returns_200(tmp_path, monkeypatch):
    import web as web_module
    monkeypatch.setattr(web_module, "TRANSCRIPTS_DIR", tmp_path)
    make_transcript(tmp_path, "2026-01-01_session.txt", [
        "[Alice 10:00:00]: dragon strikes",
        "[Bob 10:00:01]: I dodge",
    ])
    from fastapi.testclient import TestClient
    client = TestClient(web_module.app)
    resp = client.get("/stats")
    assert resp.status_code == 200
    assert "dragon" in resp.text
```

- [ ] **Step 2: Run to confirm it fails**

```bash
python -m pytest tests/test_web.py::test_stats_route_returns_200 -v
```

Expected: FAIL with 404 (route not found)

- [ ] **Step 3: Add `/stats` route to `web.py`**

Add after the `/session/{filename}` route (before the `from urllib.parse` line):

```python
@app.get("/stats", response_class=HTMLResponse)
async def stats_view(request: Request):
    import json as _json
    files = sorted(
        (f for f in TRANSCRIPTS_DIR.iterdir() if _is_session(f)),
        key=lambda p: p.stat().st_mtime,
    ) if TRANSCRIPTS_DIR.exists() else []
    stats = compute_stats(files)
    return templates.TemplateResponse(request, "stats.html", {
        "stats": stats,
        "word_counts_json": _json.dumps(stats["word_counts"]),
        "sessions_for_scope": get_sessions(),
    })
```

- [ ] **Step 4: Create `web/templates/stats.html` skeleton**

```html
{% extends "base.html" %}
{% block title %}Stats — Scrollkeeper{% endblock %}
{% block content %}
<div class="stats-header">
  <h1>Campaign Stats</h1>
  <div class="stat-chips">
    <span class="stat-chip">{{ stats.totals.sessions }} sessions</span>
    <span class="stat-chip">{{ stats.totals.lines }} lines</span>
    <span class="stat-chip">{{ stats.totals.speakers }} speakers</span>
  </div>
</div>

<section class="stats-section">
  <h2>Words</h2>
  <p>Word visualization coming in Task 3.</p>
  <script>
    const WORD_DATA = {{ word_counts_json | safe }};
    const STOPWORDS = new Set({{ stopwords_json | safe }});
  </script>
</section>

<section class="stats-section">
  <h2>Speakers</h2>
  <div class="speaker-leaderboard">
    {% for name, info in stats.speakers.items() %}
    <div class="lb-row">
      <span class="lb-name" style="color: {{ info.color }}">{{ name | e }}</span>
      <span class="lb-stat">{{ info.lines }} lines</span>
      <span class="lb-stat">{{ info.words }} words</span>
      <span class="lb-stat">{{ info.sessions }} session{{ 's' if info.sessions != 1 }}</span>
    </div>
    {% endfor %}
  </div>
</section>

<section class="stats-section">
  <h2>Session Activity</h2>
  <div class="activity-chart">
    {% set max_lines = stats.sessions | map(attribute='lines') | max | default(1) %}
    {% for s in stats.sessions %}
    <div class="activity-bar-wrap" title="{{ s.title }}: {{ s.lines }} lines">
      <div class="activity-bar" style="height: {{ (s.lines / max_lines * 100) | int }}%"></div>
      <a href="/session/{{ s.filename | urlencode }}" class="activity-label">{{ s.title | truncate(12, True, '') }}</a>
    </div>
    {% endfor %}
  </div>
</section>

<section class="stats-section">
  <h2>Ask Claude</h2>
  <p>Q&amp;A panel coming in Task 5.</p>
</section>
{% endblock %}
```

- [ ] **Step 5: Pass `stopwords_json` in the route**

Update the `/stats` route to include stopwords:

```python
@app.get("/stats", response_class=HTMLResponse)
async def stats_view(request: Request):
    import json as _json
    files = sorted(
        (f for f in TRANSCRIPTS_DIR.iterdir() if _is_session(f)),
        key=lambda p: p.stat().st_mtime,
    ) if TRANSCRIPTS_DIR.exists() else []
    stats = compute_stats(files)
    return templates.TemplateResponse(request, "stats.html", {
        "stats": stats,
        "word_counts_json": _json.dumps(stats["word_counts"]),
        "stopwords_json": _json.dumps(list(_STOPWORDS)),
        "sessions_for_scope": get_sessions(),
    })
```

- [ ] **Step 6: Run test**

```bash
python -m pytest tests/test_web.py::test_stats_route_returns_200 -v
```

Expected: PASS

- [ ] **Step 7: Commit**

```bash
git add web.py web/templates/stats.html tests/test_web.py
git commit -m "feat: add /stats route and template skeleton"
```

---

## Task 3: Word visualization (three modes)

**Files:**
- Modify: `web/templates/stats.html`
- Modify: `web/static/style.css`

- [ ] **Step 1: Replace the Words section in `stats.html`**

Replace the entire `<section class="stats-section">` block that contains `<h2>Words</h2>` with:

```html
<section class="stats-section">
  <h2>Words</h2>
  <div class="viz-controls">
    <div class="viz-toggle">
      <button class="viz-btn active" onclick="setMode('cloud')">Cloud</button>
      <button class="viz-btn" onclick="setMode('ranked')">Ranked</button>
      <button class="viz-btn" onclick="setMode('grid')">Speaker Grid</button>
    </div>
    <label class="stopword-toggle">
      <input type="checkbox" id="stopword-cb" checked onchange="render()">
      Hide common words
    </label>
  </div>

  <div id="viz-cloud" class="viz-panel word-cloud"></div>

  <div id="viz-ranked" class="viz-panel" style="display:none">
    <table class="ranked-table">
      <thead><tr><th onclick="sortRanked('word')">Word</th><th onclick="sortRanked('count')">Count</th><th>Frequency</th></tr></thead>
      <tbody id="ranked-body"></tbody>
    </table>
  </div>

  <div id="viz-grid" class="viz-panel" style="display:none">
    <div id="speaker-grid"></div>
  </div>

  <script>
    const WORD_DATA = {{ word_counts_json | safe }};
    const STOPWORDS = new Set({{ stopwords_json | safe }});
    let currentMode = 'cloud';
    let rankSortCol = 'count';

    function filteredWords() {
      const hideStop = document.getElementById('stopword-cb').checked;
      return Object.entries(WORD_DATA)
        .filter(([w]) => !hideStop || !STOPWORDS.has(w))
        .sort((a, b) => b[1].total - a[1].total);
    }

    function setMode(mode) {
      currentMode = mode;
      document.querySelectorAll('.viz-btn').forEach(b => b.classList.remove('active'));
      event.target.classList.add('active');
      document.querySelectorAll('.viz-panel').forEach(p => p.style.display = 'none');
      document.getElementById('viz-' + mode).style.display = '';
      render();
    }

    function render() {
      if (currentMode === 'cloud') renderCloud();
      else if (currentMode === 'ranked') renderRanked();
      else renderGrid();
    }

    function renderCloud() {
      const words = filteredWords().slice(0, 80);
      if (!words.length) { document.getElementById('viz-cloud').innerHTML = '<p class="dim">No data.</p>'; return; }
      const maxCount = words[0][1].total;
      const minCount = words[words.length - 1][1].total;
      const el = document.getElementById('viz-cloud');
      el.innerHTML = words.map(([word, data]) => {
        const t = maxCount === minCount ? 1 : (data.total - minCount) / (maxCount - minCount);
        const size = (0.8 + t * 1.8).toFixed(2);
        const rot = ((word.charCodeAt(0) * 7 + word.charCodeAt(word.length-1) * 13) % 17 - 8);
        const dominant = Object.entries(data.by_speaker).sort((a,b)=>b[1]-a[1])[0];
        return `<a href="/?q=${encodeURIComponent(word)}" class="cloud-word"
          style="font-size:${size}rem;transform:rotate(${rot}deg)"
          title="${word}: ${data.total}">${word}</a>`;
      }).join('');
    }

    function renderRanked() {
      const words = filteredWords();
      const maxCount = words.length ? words[0][1].total : 1;
      const sorted = rankSortCol === 'word'
        ? [...words].sort((a,b) => a[0].localeCompare(b[0]))
        : words;
      const tbody = document.getElementById('ranked-body');
      tbody.innerHTML = sorted.map(([word, data]) => {
        const pct = (data.total / maxCount * 100).toFixed(1);
        return `<tr>
          <td><a href="/?q=${encodeURIComponent(word)}">${word}</a></td>
          <td>${data.total}</td>
          <td><div class="freq-bar" style="width:${pct}%"></div></td>
        </tr>`;
      }).join('');
    }

    function sortRanked(col) { rankSortCol = col; renderRanked(); }

    function renderGrid() {
      const words = filteredWords().slice(0, 30);
      const speakers = [...new Set(Object.values(WORD_DATA).flatMap(d => Object.keys(d.by_speaker)))];
      if (!words.length || !speakers.length) { document.getElementById('speaker-grid').innerHTML = '<p class="dim">No data.</p>'; return; }
      const maxCell = Math.max(...words.flatMap(([,d]) => speakers.map(s => d.by_speaker[s] || 0)));
      const COLORS = {{ _colors_json | safe }};
      let html = `<div class="sg-wrap" style="grid-template-columns: 8rem repeat(${speakers.length}, 1fr)">`;
      html += '<div class="sg-header"></div>';
      speakers.forEach(s => {
        const color = COLORS[Math.abs(s.split('').reduce((a,c)=>a+c.charCodeAt(0),0)) % COLORS.length];
        html += `<div class="sg-header" style="color:${color}">${s}</div>`;
      });
      words.forEach(([word, data]) => {
        html += `<div class="sg-word"><a href="/?q=${encodeURIComponent(word)}">${word}</a></div>`;
        speakers.forEach(s => {
          const count = data.by_speaker[s] || 0;
          const opacity = maxCell > 0 ? (count / maxCell) : 0;
          html += `<div class="sg-cell" style="background:rgba(123,104,238,${opacity.toFixed(2)})" title="${s}: ${count}">${count || ''}</div>`;
        });
      });
      html += '</div>';
      document.getElementById('speaker-grid').innerHTML = html;
    }

    render();
  </script>
</section>
```

- [ ] **Step 2: Pass `_colors_json` in the `/stats` route**

In `web.py`, update the `/stats` route context to include:

```python
"_colors_json": _json.dumps(_COLORS),
```

- [ ] **Step 3: Add CSS for word visualization to `web/static/style.css`**

Append to the end of `style.css`:

```css
/* ── Stats page ──────────────────────────────────────────────────────────── */
.stats-header { margin-bottom: 2rem; }
.stats-header h1 { font-size: 1.75rem; margin-bottom: .75rem; }
.stat-chips { display: flex; gap: .5rem; flex-wrap: wrap; }
.stat-chip {
  background: var(--surface-2); border: 1px solid var(--border);
  border-radius: 99px; padding: .25rem .75rem; font-size: .8rem; color: var(--dim);
}
.stats-section { margin-bottom: 3rem; }
.stats-section h2 { font-size: 1.1rem; color: var(--dim); text-transform: uppercase;
  letter-spacing: .08em; margin-bottom: 1rem; }

/* ── Viz controls ────────────────────────────────────────────────────────── */
.viz-controls { display: flex; align-items: center; gap: 1rem; margin-bottom: 1rem; flex-wrap: wrap; }
.viz-toggle { display: flex; border: 1px solid var(--border); border-radius: 6px; overflow: hidden; }
.viz-btn {
  background: none; border: none; border-right: 1px solid var(--border);
  color: var(--dim); padding: .35rem .85rem; cursor: pointer; font-size: .85rem; transition: .15s;
}
.viz-btn:last-child { border-right: none; }
.viz-btn.active { background: var(--accent); color: #fff; }
.viz-btn:hover:not(.active) { background: var(--surface-2); color: var(--text); }
.stopword-toggle { font-size: .85rem; color: var(--dim); cursor: pointer; display: flex; align-items: center; gap: .4rem; }

/* ── Word cloud ──────────────────────────────────────────────────────────── */
.word-cloud { display: flex; flex-wrap: wrap; gap: .5rem .75rem; align-items: center;
  padding: 1rem; background: var(--surface); border-radius: 8px; min-height: 120px; }
.cloud-word {
  display: inline-block; color: var(--text); text-decoration: none;
  transition: opacity .15s; line-height: 1.2;
}
.cloud-word:hover { opacity: .7; }

/* ── Ranked list ─────────────────────────────────────────────────────────── */
.ranked-table { width: 100%; border-collapse: collapse; font-size: .9rem; }
.ranked-table th {
  text-align: left; padding: .4rem .6rem; color: var(--dim); font-weight: 500;
  border-bottom: 1px solid var(--border); cursor: pointer; user-select: none;
}
.ranked-table th:hover { color: var(--text); }
.ranked-table td { padding: .3rem .6rem; border-bottom: 1px solid var(--border); }
.ranked-table td:first-child a { color: var(--text); text-decoration: none; }
.ranked-table td:first-child a:hover { color: var(--accent-2); }
.freq-bar { height: 8px; background: var(--accent); border-radius: 2px; min-width: 2px; }

/* ── Speaker grid ────────────────────────────────────────────────────────── */
.sg-wrap {
  display: grid; gap: 2px;
  background: var(--surface); border-radius: 8px; padding: .5rem; overflow-x: auto;
}
.sg-header { font-size: .75rem; color: var(--dim); padding: .25rem .4rem;
  font-weight: 600; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.sg-word { font-size: .8rem; padding: .25rem .4rem; display: flex; align-items: center; }
.sg-word a { color: var(--text); text-decoration: none; }
.sg-word a:hover { color: var(--accent-2); }
.sg-cell { font-size: .75rem; color: var(--dim); display: flex; align-items: center;
  justify-content: center; border-radius: 3px; padding: .2rem; min-height: 1.6rem; }

/* ── Speaker leaderboard ─────────────────────────────────────────────────── */
.speaker-leaderboard { display: flex; flex-direction: column; gap: .5rem; }
.lb-row {
  display: flex; align-items: center; gap: 1.5rem;
  background: var(--surface); border: 1px solid var(--border);
  border-radius: 6px; padding: .6rem 1rem; font-size: .9rem;
}
.lb-name { font-weight: 600; min-width: 8rem; }
.lb-stat { color: var(--dim); }

/* ── Activity chart ──────────────────────────────────────────────────────── */
.activity-chart {
  display: flex; align-items: flex-end; gap: 4px;
  height: 120px; padding: .5rem;
  background: var(--surface); border-radius: 8px; overflow-x: auto;
}
.activity-bar-wrap { display: flex; flex-direction: column; align-items: center;
  justify-content: flex-end; height: 100%; min-width: 32px; }
.activity-bar { background: var(--accent); border-radius: 3px 3px 0 0;
  width: 24px; min-height: 3px; transition: opacity .15s; }
.activity-bar-wrap:hover .activity-bar { opacity: .7; }
.activity-label { font-size: .6rem; color: var(--dim); margin-top: 4px;
  writing-mode: vertical-lr; text-orientation: mixed; max-height: 60px;
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap; text-decoration: none; }
.activity-label:hover { color: var(--accent-2); }

/* ── Ask Claude panel ────────────────────────────────────────────────────── */
.ask-panel { background: var(--surface); border: 1px solid var(--border); border-radius: 8px; padding: 1rem; }
.ask-row { display: flex; gap: .5rem; margin-bottom: .75rem; flex-wrap: wrap; }
.ask-input {
  flex: 1; min-width: 200px; background: var(--surface-2); border: 1px solid var(--border);
  border-radius: 6px; color: var(--text); padding: .5rem .75rem; font-size: .9rem;
}
.ask-input:focus { outline: none; border-color: var(--accent); }
.ask-scope {
  background: var(--surface-2); border: 1px solid var(--border);
  border-radius: 6px; color: var(--dim); padding: .5rem .75rem; font-size: .85rem;
}
.ask-submit {
  background: var(--accent); color: #fff; border: none; border-radius: 6px;
  padding: .5rem 1rem; font-size: .9rem; cursor: pointer; transition: opacity .15s;
}
.ask-submit:hover { opacity: .85; }
.ask-answer { margin-top: .75rem; line-height: 1.65; white-space: pre-wrap;
  font-size: .9rem; color: var(--text); }
.ask-error { color: #e63946; font-size: .9rem; margin-top: .5rem; }
.htmx-request .ask-submit { opacity: .5; pointer-events: none; }
```

- [ ] **Step 4: Verify the page renders in browser**

```bash
cd /home/jimby/discord-transcriber && uvicorn web:app --port 8080 --reload &
```

Open `http://localhost:8080/stats` — confirm all three viz mode buttons work, stopword toggle filters words, cloud words are sized by frequency.

- [ ] **Step 5: Kill dev server and commit**

```bash
pkill -f "uvicorn web:app" 2>/dev/null; git add web.py web/templates/stats.html web/static/style.css
git commit -m "feat: add word visualization (cloud, ranked, speaker grid)"
```

---

## Task 4: `/ask` route + Q&A panel

**Files:**
- Modify: `web.py`
- Modify: `web/templates/stats.html`
- Modify: `tests/test_web.py`

- [ ] **Step 1: Add failing test for `/ask`**

Add to `tests/test_web.py`:

```python
def test_ask_route_returns_answer(tmp_path, monkeypatch):
    import web as web_module
    import subprocess
    monkeypatch.setattr(web_module, "TRANSCRIPTS_DIR", tmp_path)
    make_transcript(tmp_path, "2026-01-01_session.txt", ["[Alice 10:00:00]: the dragon attacks"])

    fake_result = subprocess.CompletedProcess([], 0, stdout="Alice talked about a dragon.", stderr="")
    monkeypatch.setattr(subprocess, "run", lambda *a, **kw: fake_result)

    from fastapi.testclient import TestClient
    client = TestClient(web_module.app)
    resp = client.post("/ask", data={"question": "Who spoke?", "scope": "all"})
    assert resp.status_code == 200
    assert "dragon" in resp.text


def test_ask_route_missing_claude(tmp_path, monkeypatch):
    import web as web_module
    import subprocess
    monkeypatch.setattr(web_module, "TRANSCRIPTS_DIR", tmp_path)
    make_transcript(tmp_path, "2026-01-01_session.txt", ["[Alice 10:00:00]: hello"])
    monkeypatch.setattr(subprocess, "run", lambda *a, **kw: (_ for _ in ()).throw(FileNotFoundError()))

    from fastapi.testclient import TestClient
    client = TestClient(web_module.app)
    resp = client.post("/ask", data={"question": "test", "scope": "all"})
    assert resp.status_code == 200
    assert "not available" in resp.text


def test_ask_route_empty_question(tmp_path, monkeypatch):
    import web as web_module
    monkeypatch.setattr(web_module, "TRANSCRIPTS_DIR", tmp_path)
    from fastapi.testclient import TestClient
    client = TestClient(web_module.app)
    resp = client.post("/ask", data={"question": "", "scope": "all"})
    assert resp.status_code == 200
    assert "enter a question" in resp.text.lower()
```

- [ ] **Step 2: Run to confirm they fail**

```bash
python -m pytest tests/test_web.py -k "ask_route" -v
```

Expected: FAIL with 405 (route not found)

- [ ] **Step 3: Add `/ask` route to `web.py`**

Add `import subprocess` at the top of `web.py` (with other imports). Then add the route after `/stats`:

```python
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
```

- [ ] **Step 4: Run tests**

```bash
python -m pytest tests/test_web.py -k "ask_route" -v
```

Expected: all 3 PASS

- [ ] **Step 5: Replace the Ask Claude section in `stats.html`**

Replace the `<section class="stats-section">` block with `<h2>Ask Claude</h2>` and the placeholder paragraph:

```html
<section class="stats-section">
  <h2>Ask Claude</h2>
  <div class="ask-panel">
    <form hx-post="/ask" hx-target="#ask-response" hx-swap="innerHTML" hx-indicator=".ask-submit">
      <div class="ask-row">
        <input class="ask-input" type="text" name="question" placeholder="Ask anything about your sessions…" autocomplete="off">
        <select class="ask-scope" name="scope">
          <option value="all">All sessions</option>
          {% for s in sessions_for_scope %}
          <option value="{{ s.filename | e }}">{{ s.title | e }}</option>
          {% endfor %}
        </select>
        <button class="ask-submit" type="submit">Ask</button>
      </div>
    </form>
    <div id="ask-response"></div>
  </div>
</section>
```

- [ ] **Step 6: Run all tests and commit**

```bash
python -m pytest tests/test_web.py -v
git add web.py web/templates/stats.html tests/test_web.py
git commit -m "feat: add /ask route and Claude Q&A panel"
```

---

## Task 5: Session page Stats & Insights section

**Files:**
- Modify: `web.py`
- Modify: `web/templates/session.html`

- [ ] **Step 1: Extend the `/session/{filename}` route in `web.py` to pass stats**

In the `session_view` function, after the existing `speakers` dict and `summary` are built, add before the `return`:

```python
import json as _json_mod
session_stats = compute_stats([path])
session_word_counts_json = _json_mod.dumps(session_stats["word_counts"])
stopwords_json = _json_mod.dumps(list(_STOPWORDS))
colors_json = _json_mod.dumps(_COLORS)
```

And add to the `TemplateResponse` context dict:

```python
"session_word_counts_json": session_word_counts_json,
"stopwords_json": stopwords_json,
"_colors_json": colors_json,
"sessions_for_scope": get_sessions(),
"session_filename": safe,
```

- [ ] **Step 2: Add the collapsible Stats & Insights block to `session.html`**

Insert this block immediately after the closing `</details>` of the AI Summary block (after line 25, before the speakers section):

```html
<details class="summary-wrap stats-insights">
  <summary>Stats &amp; Insights</summary>
  <div class="stats-insights-body">

    <div class="si-section">
      <div class="viz-controls">
        <div class="viz-toggle">
          <button class="viz-btn active" onclick="setSIMode('cloud')">Cloud</button>
          <button class="viz-btn" onclick="setSIMode('ranked')">Ranked</button>
          <button class="viz-btn" onclick="setSIMode('grid')">Speaker Grid</button>
        </div>
        <label class="stopword-toggle">
          <input type="checkbox" id="si-stopword-cb" checked onchange="siRender()">
          Hide common words
        </label>
      </div>
      <div id="si-viz-cloud" class="viz-panel word-cloud"></div>
      <div id="si-viz-ranked" class="viz-panel" style="display:none">
        <table class="ranked-table">
          <thead><tr><th onclick="siSortRanked('word')">Word</th><th onclick="siSortRanked('count')">Count</th><th>Frequency</th></tr></thead>
          <tbody id="si-ranked-body"></tbody>
        </table>
      </div>
      <div id="si-viz-grid" class="viz-panel" style="display:none">
        <div id="si-speaker-grid"></div>
      </div>
    </div>

    <div class="si-section">
      <h3 class="si-heading">Ask Claude</h3>
      <div class="ask-panel">
        <form hx-post="/ask" hx-target="#si-ask-response" hx-swap="innerHTML" hx-indicator=".ask-submit">
          <div class="ask-row">
            <input class="ask-input" type="text" name="question" placeholder="Ask about this session…" autocomplete="off">
            <select class="ask-scope" name="scope">
              <option value="{{ session_filename | e }}" selected>This session</option>
              <option value="all">All sessions</option>
              {% for s in sessions_for_scope %}
              {% if s.filename != session_filename %}
              <option value="{{ s.filename | e }}">{{ s.title | e }}</option>
              {% endif %}
              {% endfor %}
            </select>
            <button class="ask-submit" type="submit">Ask</button>
          </div>
        </form>
        <div id="si-ask-response"></div>
      </div>
    </div>

  </div>
</details>

<script>
(function() {
  const SI_WORD_DATA = {{ session_word_counts_json | safe }};
  const SI_STOPWORDS = new Set({{ stopwords_json | safe }});
  const SI_COLORS = {{ _colors_json | safe }};
  let siMode = 'cloud';
  let siRankSort = 'count';

  function siFiltered() {
    const hideStop = document.getElementById('si-stopword-cb').checked;
    return Object.entries(SI_WORD_DATA)
      .filter(([w]) => !hideStop || !SI_STOPWORDS.has(w))
      .sort((a, b) => b[1].total - a[1].total);
  }

  window.setSIMode = function(mode) {
    siMode = mode;
    document.querySelectorAll('.stats-insights .viz-btn').forEach(b => b.classList.remove('active'));
    event.target.classList.add('active');
    ['cloud','ranked','grid'].forEach(m => {
      document.getElementById('si-viz-' + m).style.display = m === mode ? '' : 'none';
    });
    siRender();
  };

  window.siSortRanked = function(col) { siRankSort = col; siRender(); };

  window.siRender = function() {
    if (siMode === 'cloud') {
      const words = siFiltered().slice(0, 80);
      const maxC = words.length ? words[0][1].total : 1;
      const minC = words.length ? words[words.length-1][1].total : 1;
      document.getElementById('si-viz-cloud').innerHTML = words.map(([word, data]) => {
        const t = maxC === minC ? 1 : (data.total - minC) / (maxC - minC);
        const size = (0.8 + t * 1.8).toFixed(2);
        const rot = ((word.charCodeAt(0) * 7 + word.charCodeAt(word.length-1) * 13) % 17 - 8);
        return `<a href="/?q=${encodeURIComponent(word)}" class="cloud-word"
          style="font-size:${size}rem;transform:rotate(${rot}deg)"
          title="${word}: ${data.total}">${word}</a>`;
      }).join('') || '<p class="dim">No data.</p>';
    } else if (siMode === 'ranked') {
      const words = siFiltered();
      const maxC = words.length ? words[0][1].total : 1;
      const sorted = siRankSort === 'word' ? [...words].sort((a,b)=>a[0].localeCompare(b[0])) : words;
      document.getElementById('si-ranked-body').innerHTML = sorted.map(([word, data]) =>
        `<tr><td><a href="/?q=${encodeURIComponent(word)}">${word}</a></td>
         <td>${data.total}</td>
         <td><div class="freq-bar" style="width:${(data.total/maxC*100).toFixed(1)}%"></div></td></tr>`
      ).join('');
    } else {
      const words = siFiltered().slice(0, 30);
      const speakers = [...new Set(Object.values(SI_WORD_DATA).flatMap(d => Object.keys(d.by_speaker)))];
      if (!words.length || !speakers.length) {
        document.getElementById('si-speaker-grid').innerHTML = '<p class="dim">No data.</p>';
        return;
      }
      const maxCell = Math.max(...words.flatMap(([,d]) => speakers.map(s => d.by_speaker[s] || 0)));
      let html = `<div class="sg-wrap" style="grid-template-columns: 8rem repeat(${speakers.length}, 1fr)">`;
      html += '<div class="sg-header"></div>';
      speakers.forEach(s => {
        const color = SI_COLORS[Math.abs(s.split('').reduce((a,c)=>a+c.charCodeAt(0),0)) % SI_COLORS.length];
        html += `<div class="sg-header" style="color:${color}">${s}</div>`;
      });
      words.forEach(([word, data]) => {
        html += `<div class="sg-word"><a href="/?q=${encodeURIComponent(word)}">${word}</a></div>`;
        speakers.forEach(s => {
          const count = data.by_speaker[s] || 0;
          const opacity = maxCell > 0 ? count / maxCell : 0;
          html += `<div class="sg-cell" style="background:rgba(123,104,238,${opacity.toFixed(2)})" title="${s}: ${count}">${count || ''}</div>`;
        });
      });
      html += '</div>';
      document.getElementById('si-speaker-grid').innerHTML = html;
    }
  };

  // Only render when opened (perf: skip if no data)
  document.querySelector('.stats-insights').addEventListener('toggle', function() {
    if (this.open) siRender();
  });
})();
</script>
```

- [ ] **Step 3: Add CSS for the stats-insights section to `style.css`**

Append to end of `style.css`:

```css
/* ── Session stats & insights ────────────────────────────────────────────── */
.stats-insights-body { padding: 1rem 0; display: flex; flex-direction: column; gap: 1.5rem; }
.si-section { }
.si-heading { font-size: .85rem; color: var(--dim); text-transform: uppercase;
  letter-spacing: .08em; margin-bottom: .75rem; font-weight: 500; }
```

- [ ] **Step 4: Verify in browser**

Start the server and open any session page. Expand "Stats & Insights" — confirm the word cloud renders for that session, speaker grid shows correctly, and the Ask Claude form submits.

```bash
uvicorn web:app --port 8080 --reload
```

Open `http://localhost:8080/session/<any_session_filename>`, expand the Stats & Insights section.

- [ ] **Step 5: Stop server and commit**

```bash
pkill -f "uvicorn web:app" 2>/dev/null
git add web.py web/templates/session.html web/static/style.css
git commit -m "feat: add Stats & Insights section to session page"
```

---

## Task 6: Add stats nav link + run full test suite

**Files:**
- Modify: `web/templates/base.html`
- Modify: `tests/test_web.py`

- [ ] **Step 1: Add Stats link to the header in `base.html`**

Replace:
```html
    <a href="/" class="logo">Scrollkeeper</a>
```
With:
```html
    <a href="/" class="logo">Scrollkeeper</a>
    <nav class="main-nav">
      <a href="/stats" class="nav-link">Stats</a>
    </nav>
```

- [ ] **Step 2: Add nav CSS to `style.css`**

Append:
```css
/* ── Nav ─────────────────────────────────────────────────────────────────── */
header { display: flex; align-items: center; gap: 1.5rem; }
.main-nav { display: flex; gap: 1rem; }
.nav-link { color: var(--dim); text-decoration: none; font-size: .9rem; transition: color .15s; }
.nav-link:hover { color: var(--text); }
```

- [ ] **Step 3: Run full test suite**

```bash
python -m pytest tests/test_web.py -v
```

Expected: all tests PASS

- [ ] **Step 4: Final commit**

```bash
git add web/templates/base.html web/static/style.css
git commit -m "feat: add Stats nav link to header"
```

---

## Self-Review Notes

- `compute_stats` receives `list` not `list[Path]` to avoid import issues in tests — `Path(f)` wrapping handles both strings and Path objects.
- `build_context` accepts optional `transcripts_dir` parameter for testability (tests pass `tmp_path` directly).
- `_json_mod` alias used inside `session_view` to avoid shadowing the module-level `import json as _json` in `/stats`.
- Word viz JS is duplicated between `stats.html` and `session.html` (with `SI_` prefix on session page) — intentional to keep templates self-contained and avoid a shared JS file dependency.
- The `<details toggle>` event on the session page defers `siRender()` until the section is actually opened — avoids rendering work for sessions without stats data visible.
