# Lexicon Enrichment Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Enrich the web UI's word/"Lexicon" stats with session-scoped viewing, arbitrary word search, a richer blocklist, and per-speaker "signature words" — using only data already computed locally (no new LLM calls, no wiki dependency).

**Architecture:** `/stats` gains an optional `?session=<filename>` scope, reusing the existing `compute_stats()` function against one file instead of all of them. `session.html`'s duplicated embedded Lexicon panel is deleted and replaced with a link into the now-scoped `/stats` page, eliminating ~150 lines of copy-pasted JS. Word search, manual blocklisting, and signature words are all pure client-side additions against JSON already being sent to the page (once the existing top-100 cap is removed).

**Tech Stack:** FastAPI + Jinja2 (`web.py`, `web/templates/`), vanilla JS (`web/static/`), pytest + `fastapi.testclient.TestClient` (existing pattern in `tests/test_web.py`).

## Global Constraints

- No new LLM/Claude subprocess calls anywhere in this feature.
- No new backend endpoints beyond extending the existing `/stats` route with a query param.
- No server-side persistence for the blocklist — `localStorage` via the existing `WordBlocklist` API (`web/static/wordblock.js`) stays as the only store.
- Word keys extracted by `_WORD_RE` (`[a-z]+(?:'[a-z]+)?`) can only ever contain lowercase letters and apostrophes — safe to interpolate into `innerHTML` without escaping. Anything that echoes **raw user input** (the search box's live value) or **speaker names** (arbitrary Discord usernames) into `innerHTML` must be escaped — these are not regex-constrained.

---

### Task 1: Remove the word-count cap

**Files:**
- Modify: `web.py` (`compute_stats` function, ~lines 104–164)
- Test: `tests/test_web.py`

**Interfaces:**
- Produces: `compute_stats(files: list) -> dict` now returns **all** words in `result["word_counts"]`, not just the top 100. Shape of each entry unchanged: `{"total": int, "by_speaker": {name: count}}`.

- [ ] **Step 1: Update the existing cap test to expect no cap**

In `tests/test_web.py`, replace `test_compute_stats_top_100_limit`:

```python
def test_compute_stats_no_word_cap(tmp_path):
    from web import compute_stats
    lines = [f"[Alice 10:00:00]: uniqueword{i}" for i in range(200)]
    f = make_transcript(tmp_path, "2026-01-01_session.txt", lines)
    result = compute_stats([f])
    assert len(result["word_counts"]) == 200
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_web.py::test_compute_stats_no_word_cap -v`
Expected: FAIL — `assert 100 == 200` (current code still caps at 100)

- [ ] **Step 3: Remove the cap in `compute_stats`**

In `web.py`, find:

```python
    top_words = sorted(word_counts.items(), key=lambda x: x[1]["total"], reverse=True)[:100]
    word_counts_out = {
        w: {"total": d["total"], "by_speaker": dict(d["by_speaker"])}
        for w, d in top_words
    }
```

Replace with:

```python
    all_words = sorted(word_counts.items(), key=lambda x: x[1]["total"], reverse=True)
    word_counts_out = {
        w: {"total": d["total"], "by_speaker": dict(d["by_speaker"])}
        for w, d in all_words
    }
```

- [ ] **Step 4: Run the full test file to verify it passes and nothing else broke**

Run: `python -m pytest tests/test_web.py -v`
Expected: all PASS

- [ ] **Step 5: Commit**

```bash
git add web.py tests/test_web.py
git commit -m "feat: remove top-100 cap on word stats"
```

---

### Task 2: Session-scoped `/stats` route + scope dropdown

**Files:**
- Modify: `web.py` (`stats_view` function, ~lines 354–368)
- Modify: `web/templates/stats.html` (header block, ~lines 4–11)
- Modify: `web/static/style.css` (near `.stat-chips`, ~line 541)
- Test: `tests/test_web.py`

**Interfaces:**
- Consumes: `compute_stats(files: list) -> dict` (Task 1), `_is_session(f: Path) -> bool`, `get_sessions() -> list[dict]` (all existing, unchanged).
- Produces: `GET /stats?session=<filename>` renders stats scoped to that one session; `GET /stats` (or `?session=all`/omitted/invalid) renders the existing all-sessions aggregate. Template context gains `selected_session: str` (`"all"` or a validated filename) for the dropdown to pre-select the right option.

- [ ] **Step 1: Write the failing tests**

In `tests/test_web.py`, add:

```python
def test_stats_route_scoped_to_session(tmp_path, monkeypatch):
    import web as web_module
    monkeypatch.setattr(web_module, "TRANSCRIPTS_DIR", tmp_path)
    make_transcript(tmp_path, "2026-01-01_session.txt", ["[Alice 10:00:00]: griffon"])
    make_transcript(tmp_path, "2026-01-02_session.txt", ["[Bob 10:00:00]: kraken"])

    from fastapi.testclient import TestClient
    client = TestClient(web_module.app)
    resp = client.get("/stats", params={"session": "2026-01-01_session.txt"})
    assert resp.status_code == 200
    assert "griffon" in resp.text
    assert "kraken" not in resp.text


def test_stats_route_invalid_session_falls_back_to_all(tmp_path, monkeypatch):
    import web as web_module
    monkeypatch.setattr(web_module, "TRANSCRIPTS_DIR", tmp_path)
    make_transcript(tmp_path, "2026-01-01_session.txt", ["[Alice 10:00:00]: griffon"])

    from fastapi.testclient import TestClient
    client = TestClient(web_module.app)
    resp = client.get("/stats", params={"session": "../../etc/passwd"})
    assert resp.status_code == 200
    assert "griffon" in resp.text
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_web.py::test_stats_route_scoped_to_session tests/test_web.py::test_stats_route_invalid_session_falls_back_to_all -v`
Expected: FAIL — `/stats` doesn't accept a `session` param yet, so both requests return the unscoped all-sessions view (first test fails because `"kraken" not in resp.text` is false).

- [ ] **Step 3: Add session scoping to `stats_view`**

In `web.py`, replace:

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
        "_colors_json": _json.dumps(_COLORS),
        "sessions_for_scope": get_sessions(),
    })
```

With:

```python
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
    return templates.TemplateResponse(request, "stats.html", {
        "stats": stats,
        "word_counts_json": _json.dumps(stats["word_counts"]),
        "stopwords_json": _json.dumps(list(_STOPWORDS)),
        "_colors_json": _json.dumps(_COLORS),
        "sessions_for_scope": get_sessions(),
        "selected_session": selected_session,
    })
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_web.py -v`
Expected: all PASS

- [ ] **Step 5: Add the scope dropdown to `stats.html`**

In `web/templates/stats.html`, replace:

```html
<div class="stats-header">
  <h1>The Chronicles</h1>
  <div class="stat-chips">
    <span class="stat-chip">{{ stats.totals.sessions }} sessions</span>
    <span class="stat-chip">{{ stats.totals.lines }} lines spoken</span>
    <span class="stat-chip">{{ stats.totals.speakers }} voices</span>
  </div>
</div>
```

With:

```html
<div class="stats-header">
  <h1>The Chronicles</h1>
  <div class="stat-chips">
    <span class="stat-chip">{{ stats.totals.sessions }} sessions</span>
    <span class="stat-chip">{{ stats.totals.lines }} lines spoken</span>
    <span class="stat-chip">{{ stats.totals.speakers }} voices</span>
  </div>
  <select class="ask-scope stats-scope-select"
          onchange="location.href = this.value === 'all' ? '/stats' : '/stats?session=' + encodeURIComponent(this.value)">
    <option value="all" {{ "selected" if selected_session == "all" }}>All sessions</option>
    {% for s in sessions_for_scope %}
    <option value="{{ s.filename | e }}" {{ "selected" if selected_session == s.filename }}>{{ s.title | e }}</option>
    {% endfor %}
  </select>
</div>
```

- [ ] **Step 6: Add spacing CSS for the new dropdown**

In `web/static/style.css`, after the `.stat-chip { ... }` rule (~line 547), add:

```css
.stats-scope-select { margin-top: 0.75rem; }
```

- [ ] **Step 7: Manually verify the dropdown in the browser**

Run: `docker compose restart web` (or `python web.py` if running outside Docker), then open `http://localhost:3000/stats` in a browser.
Expected: a session dropdown appears under the stat chips; selecting a session navigates to `/stats?session=<file>` and shows only that session's word cloud/leaderboard-relevant data; selecting "All sessions" returns to the aggregate view.

- [ ] **Step 8: Commit**

```bash
git add web.py web/templates/stats.html web/static/style.css tests/test_web.py
git commit -m "feat: add session-scoped view to the stats page"
```

---

### Task 3: Remove session.html's embedded Lexicon panel, link to scoped `/stats`

**Files:**
- Modify: `web.py` (`session_view` function, ~lines 304–351)
- Modify: `web/templates/session.html` (lines 38–73 and 99–206)
- Modify: `web/static/style.css` (add near existing `.back`/header styles)
- Test: `tests/test_web.py`

**Interfaces:**
- Consumes: `/stats?session=<filename>` from Task 2.
- Produces: `session_view` no longer computes or exposes `session_word_counts_json` / `stopwords_json` / `_colors_json` (dead now that the embedded panel is gone). `session.html` links out to `/stats?session=<filename>` instead of rendering its own copy of the Lexicon.

- [ ] **Step 1: Write the failing test**

In `tests/test_web.py`, add:

```python
def test_session_route_links_to_scoped_stats(tmp_path, monkeypatch):
    import web as web_module
    monkeypatch.setattr(web_module, "TRANSCRIPTS_DIR", tmp_path)
    make_transcript(tmp_path, "2026-01-01_session.txt", ["[Alice 10:00:00]: griffon"])

    from fastapi.testclient import TestClient
    client = TestClient(web_module.app)
    resp = client.get("/session/2026-01-01_session.txt")
    assert resp.status_code == 200
    assert "/stats?session=2026-01-01_session.txt" in resp.text
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_web.py::test_session_route_links_to_scoped_stats -v`
Expected: FAIL — the link doesn't exist in `session.html` yet.

- [ ] **Step 3: Remove dead stats computation from `session_view`**

In `web.py`, replace:

```python
    summary_path = path.parent / f"{path.stem}.summary.txt"
    summary = summary_path.read_text(encoding="utf-8").strip() if summary_path.exists() else None
    import json as _json_mod
    session_stats = compute_stats([path])
    session_word_counts_json = _json_mod.dumps(session_stats["word_counts"])
    stopwords_json = _json_mod.dumps(list(_STOPWORDS))
    colors_json = _json_mod.dumps(_COLORS)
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
        "session_word_counts_json": session_word_counts_json,
        "stopwords_json": stopwords_json,
        "_colors_json": colors_json,
        "sessions_for_scope": get_sessions(),
        "session_filename": safe,
    })
```

With:

```python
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
```

- [ ] **Step 4: Replace the embedded Lexicon panel in `session.html`**

In `web/templates/session.html`, delete the entire block from:

```html
<details class="summary-wrap stats-insights">
  <summary>Stats &amp; Insights</summary>
```

through its closing:

```html
</details>
```

(this is the block starting at the `<details class="summary-wrap stats-insights">` line and ending at the matching `</details>`, roughly lines 38–73 of the original file), and replace it with:

```html
<div class="stats-insights-link">
  <a href="/stats?session={{ filename | urlencode }}" class="lexicon-link">
    <svg viewBox="0 0 16 16" fill="currentColor"><path d="M2 4h12v1.5H2zm0 3h12v1.5H2zm0 3h8v1.5H2z"/></svg>
    View Lexicon stats for this session
  </a>
</div>
```

Then delete the entire `<script>...</script>` block that immediately follows the "Ask Claude" `</details>` (the one starting with `const SI_WORD_DATA = {{ session_word_counts_json | safe }};` and ending with the `siRenderBlocklist` / `toggle` listener, roughly the original lines 99–206) — none of that JS is referenced anywhere else in the file.

- [ ] **Step 5: Add CSS for the new link**

In `web/static/style.css`, add a new rule block (e.g. near the end of the file):

```css
/* ── Session → scoped stats link ─────────────────────────────────────────── */
.stats-insights-link { margin: 1rem 0 1.5rem; }
.lexicon-link {
  display: inline-flex; align-items: center; gap: 0.4rem;
  font-family: var(--font-heading); font-size: 0.8rem; letter-spacing: 0.04em;
  color: var(--gold-dim); text-decoration: none; transition: color 0.15s;
}
.lexicon-link:hover { color: var(--gold); }
.lexicon-link svg { width: 14px; height: 14px; }
```

- [ ] **Step 6: Run tests to verify they pass**

Run: `python -m pytest tests/test_web.py -v`
Expected: all PASS

- [ ] **Step 7: Manually verify in the browser**

Run: `docker compose restart web`, open any session page at `http://localhost:3000/session/<a real transcript filename>`.
Expected: no more "Stats & Insights" collapsible section; instead a "View Lexicon stats for this session" link that navigates to `/stats?session=<filename>` and shows that session's word cloud scoped correctly (per Task 2).

- [ ] **Step 8: Commit**

```bash
git add web.py web/templates/session.html web/static/style.css tests/test_web.py
git commit -m "refactor: replace session page's embedded Lexicon with a link to scoped /stats"
```

---

### Task 4: Word search box

**Files:**
- Modify: `web/templates/stats.html` (Lexicon section HTML + inline `<script>`)
- Modify: `web/static/style.css`

**Interfaces:**
- Consumes: `WORD_DATA` (the uncapped `word_counts_json` from Task 1), already declared as a JS const in `stats.html`'s script block.
- Produces: global JS function `renderWordSearch()` and a new `escapeHtml(s)` helper, both usable by Task 5 and Task 6.

- [ ] **Step 1: Add the search input and result container**

In `web/templates/stats.html`, inside the `<section class="stats-section">` for "The Lexicon", immediately before the `<div class="viz-controls">` line, add:

```html
  <div class="word-search-row">
    <input type="text" id="word-search-input" class="ask-input word-search-input"
           placeholder="Search a word…" autocomplete="off" oninput="renderWordSearch()">
  </div>
  <div id="word-search-result" class="word-search-result" style="display:none"></div>
```

- [ ] **Step 2: Add the escaping helper and search renderer**

In `web/templates/stats.html`'s `<script>` block, immediately after the `WORD_DATA`/`STOPWORDS`/`_COLORS` const declarations, add:

```js
    function escapeHtml(s) {
      return s.replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
    }

    function renderWordSearch() {
      const raw = document.getElementById('word-search-input').value.trim().toLowerCase();
      const el  = document.getElementById('word-search-result');
      if (!raw) { el.style.display = 'none'; el.innerHTML = ''; return; }
      el.style.display = '';
      const data = WORD_DATA[raw];
      if (!data) {
        el.innerHTML = `<p class="dim" style="font-style:italic">"${escapeHtml(raw)}" hasn't been said in this scope.</p>`;
        return;
      }
      const rows = Object.entries(data.by_speaker)
        .sort((a, b) => b[1] - a[1])
        .map(([speaker, count]) => {
          const pct = (count / data.total * 100).toFixed(1);
          return `<tr><td>${escapeHtml(speaker)}</td><td>${count}</td><td>${pct}%</td></tr>`;
        }).join('');
      el.innerHTML = `
        <div class="word-search-total">"${raw}" said <strong>${data.total}</strong> time${data.total === 1 ? '' : 's'}</div>
        <table class="ranked-table">
          <thead><tr><th>Speaker</th><th>Count</th><th>% of mentions</th></tr></thead>
          <tbody>${rows}</tbody>
        </table>
        <button class="rank-block-btn word-search-block" onclick="blockWord('${raw.replace(/'/g,"\\'")}'); renderWordSearch();">⊗ Block this word</button>
      `;
    }
```

(`raw` is safe to interpolate unescaped in the *found* branch's `"${raw}" said...` line and in the `blockWord('${raw}')` call because it's only reached when `raw` is an exact key in `WORD_DATA`, whose keys are regex-constrained to `[a-z']`; the *not-found* branch echoes arbitrary typed input, so it goes through `escapeHtml`.)

- [ ] **Step 3: Add CSS**

In `web/static/style.css`, add:

```css
/* ── Word search ──────────────────────────────────────────────────────────── */
.word-search-row { margin-bottom: 0.75rem; }
.word-search-input { width: 100%; max-width: 24rem; }
.word-search-result {
  margin-bottom: 1rem; padding: 0.85rem 1rem;
  background: var(--surface); border: 1px solid var(--border);
  border-radius: var(--r);
}
.word-search-total { font-family: var(--font-heading); font-size: 0.85rem; margin-bottom: 0.5rem; }
```

- [ ] **Step 4: Manually verify in the browser**

Run: `docker compose restart web`, open `http://localhost:3000/stats`.
Expected: typing a common word (e.g. one visible in the ranked view) into the new search box shows its total and a per-speaker table with percentages; typing a nonsense string shows the "hasn't been said" message; clearing the box hides the result panel.

- [ ] **Step 5: Commit**

```bash
git add web/templates/stats.html web/static/style.css
git commit -m "feat: add word search/lookup to the Lexicon section"
```

---

### Task 5: Manual block-word input

**Files:**
- Modify: `web/templates/stats.html`
- Modify: `web/static/style.css`

**Interfaces:**
- Consumes: `WordBlocklist.block(w)` (existing, `web/static/wordblock.js`), `render()` (existing top-level re-render), `renderWordSearch()` (Task 4).
- Produces: global JS function `manualBlockWord()`.

- [ ] **Step 1: Add the manual-block input next to the search box**

In `web/templates/stats.html`, change:

```html
  <div class="word-search-row">
    <input type="text" id="word-search-input" class="ask-input word-search-input"
           placeholder="Search a word…" autocomplete="off" oninput="renderWordSearch()">
  </div>
```

To:

```html
  <div class="word-search-row">
    <input type="text" id="word-search-input" class="ask-input word-search-input"
           placeholder="Search a word…" autocomplete="off" oninput="renderWordSearch()">
    <input type="text" id="manual-block-input" class="ask-input word-search-input"
           placeholder="Block a word…" autocomplete="off"
           onkeydown="if (event.key === 'Enter') manualBlockWord()">
    <button class="ask-submit" onclick="manualBlockWord()">Block</button>
  </div>
```

- [ ] **Step 2: Add the handler function**

In `web/templates/stats.html`'s `<script>` block, after `renderWordSearch()`, add:

```js
    function manualBlockWord() {
      const input = document.getElementById('manual-block-input');
      const w = input.value.trim().toLowerCase();
      if (!w) return;
      WordBlocklist.block(w);
      input.value = '';
      render();
      renderWordSearch();
    }
```

- [ ] **Step 3: Make the row lay out side by side**

In `web/static/style.css`, replace:

```css
.word-search-row { margin-bottom: 0.75rem; }
```

With:

```css
.word-search-row { display: flex; gap: 0.5rem; margin-bottom: 0.75rem; flex-wrap: wrap; }
```

- [ ] **Step 4: Manually verify in the browser**

Run: `docker compose restart web`, open `http://localhost:3000/stats`.
Expected: typing a word into "Block a word…" and clicking Block (or pressing Enter) removes it from the cloud/ranked/grid views immediately and persists across a page reload (localStorage); the word-search result's "⊗ Block this word" button (Task 4) does the same for whatever word is currently displayed there.

- [ ] **Step 5: Commit**

```bash
git add web/templates/stats.html web/static/style.css
git commit -m "feat: add manual word-blocking input to the Lexicon section"
```

---

### Task 6: Speaker signature words

**Files:**
- Modify: `web.py` (`stats_view` function)
- Modify: `web/templates/stats.html`
- Modify: `web/static/style.css`
- Test: `tests/test_web.py`

**Interfaces:**
- Consumes: `stats["speakers"]` (existing shape: `{name: {"lines": int, "words": int, "sessions": int, "color": str}}`), `WORD_DATA`, `escapeHtml` (Task 4), `isStopword` (existing in `stats.html`'s script), `WordBlocklist.has` (existing).
- Produces: template context gains `speakers_json: str` (JSON-serialized `stats["speakers"]`); JS function `renderSignatureWords()`.

- [ ] **Step 1: Write the failing test**

In `tests/test_web.py`, add:

```python
def test_stats_route_includes_speakers_json(tmp_path, monkeypatch):
    import web as web_module
    monkeypatch.setattr(web_module, "TRANSCRIPTS_DIR", tmp_path)
    make_transcript(tmp_path, "2026-01-01_session.txt", [
        "[Alice 10:00:00]: dragon dragon dragon",
        "[Bob 10:00:01]: hi",
    ])
    from fastapi.testclient import TestClient
    client = TestClient(web_module.app)
    resp = client.get("/stats")
    assert resp.status_code == 200
    assert '"Alice"' in resp.text
    assert '"words": 3' in resp.text
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_web.py::test_stats_route_includes_speakers_json -v`
Expected: FAIL — `speakers_json` isn't in the template context yet, so `"words": 3` doesn't appear anywhere in the response.

- [ ] **Step 3: Add `speakers_json` to `stats_view`**

In `web.py`, in `stats_view`, change:

```python
    stats = compute_stats(files)
    return templates.TemplateResponse(request, "stats.html", {
        "stats": stats,
        "word_counts_json": _json.dumps(stats["word_counts"]),
        "stopwords_json": _json.dumps(list(_STOPWORDS)),
        "_colors_json": _json.dumps(_COLORS),
        "sessions_for_scope": get_sessions(),
        "selected_session": selected_session,
    })
```

To:

```python
    stats = compute_stats(files)
    return templates.TemplateResponse(request, "stats.html", {
        "stats": stats,
        "word_counts_json": _json.dumps(stats["word_counts"]),
        "speakers_json": _json.dumps(stats["speakers"]),
        "stopwords_json": _json.dumps(list(_STOPWORDS)),
        "_colors_json": _json.dumps(_COLORS),
        "sessions_for_scope": get_sessions(),
        "selected_session": selected_session,
    })
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_web.py -v`
Expected: all PASS

- [ ] **Step 5: Add the Signature Words section to `stats.html`**

In `web/templates/stats.html`, immediately after the closing `</section>` of "The Company" (the speaker leaderboard section), add:

```html
<section class="stats-section">
  <h2>Signature Words</h2>
  <div id="signature-words" class="signature-words"></div>
</section>
```

- [ ] **Step 6: Add the const and renderer**

In `web/templates/stats.html`'s `<script>` block, after the `const _COLORS = ...` line, add:

```js
    const SPEAKERS_DATA = {{ speakers_json | safe }};
```

Then, after the `renderWordSearch()` function (or `manualBlockWord()` if Task 5 already landed), add:

```js
    function renderSignatureWords() {
      const el = document.getElementById('signature-words');
      if (!el) return;
      const grandTotal = Object.values(SPEAKERS_DATA).reduce((a, s) => a + s.words, 0);
      if (!grandTotal) { el.innerHTML = '<p class="dim" style="font-style:italic">No data.</p>'; return; }
      const bySpeaker = {};
      Object.keys(SPEAKERS_DATA).forEach(s => bySpeaker[s] = []);
      Object.entries(WORD_DATA).forEach(([word, data]) => {
        if (data.total < 3 || isStopword(word) || WordBlocklist.has(word)) return;
        Object.entries(data.by_speaker).forEach(([speaker, count]) => {
          const info = SPEAKERS_DATA[speaker];
          if (!info || !info.words) return;
          const signature = (count / data.total) / (info.words / grandTotal);
          bySpeaker[speaker].push({ word, count, signature });
        });
      });
      el.innerHTML = Object.entries(bySpeaker).map(([speaker, words]) => {
        const top  = words.sort((a, b) => b.signature - a.signature).slice(0, 5);
        const info = SPEAKERS_DATA[speaker] || {};
        const tags = top.map(w =>
          `<span class="sig-word-tag">${w.word} <span class="sig-count">×${w.count}</span></span>`
        ).join('') || '<span class="dim">not enough data</span>';
        return `<div class="sig-row">
          <span class="sig-name" style="color: ${info.color || 'inherit'}">${escapeHtml(speaker)}</span>
          <span class="sig-tags">${tags}</span>
        </div>`;
      }).join('');
    }
```

- [ ] **Step 7: Call the new renderer on load**

In `web/templates/stats.html`'s `<script>` block, find the final `render();` call at the bottom of the script and change it to:

```js
    render();
    renderSignatureWords();
```

- [ ] **Step 8: Add CSS**

In `web/static/style.css`, add:

```css
/* ── Signature words ──────────────────────────────────────────────────────── */
.signature-words { display: flex; flex-direction: column; gap: 0.5rem; }
.sig-row {
  display: flex; align-items: center; gap: 1rem; flex-wrap: wrap;
  background: var(--surface); border: 1px solid var(--border);
  border-radius: var(--r); padding: 0.65rem 1.1rem;
}
.sig-name {
  font-family: var(--font-heading); font-weight: 600;
  min-width: 8rem; letter-spacing: 0.05em;
}
.sig-tags { display: flex; gap: 0.4rem; flex-wrap: wrap; }
.sig-word-tag {
  font-family: var(--font-mono); font-style: italic; font-size: 0.82rem;
  background: var(--surface-2); border: 1px solid var(--border);
  border-radius: 999px; padding: 0.15rem 0.6rem; color: var(--parchment);
}
.sig-count { color: var(--parchment-dim); font-style: normal; }
```

- [ ] **Step 9: Manually verify in the browser**

Run: `docker compose restart web`, open `http://localhost:3000/stats`.
Expected: a new "Signature Words" section below "The Company" showing, for each speaker, a handful of words they use disproportionately more than their overall talk-share would predict. Blocking a word (Task 5) or toggling "Hide common words" should be reflected next time the section re-renders (page reload).

- [ ] **Step 10: Commit**

```bash
git add web.py web/templates/stats.html web/static/style.css tests/test_web.py
git commit -m "feat: add per-speaker signature words to the Lexicon section"
```
