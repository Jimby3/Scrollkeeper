# Stats Page & Claude Q&A — Design Spec
_Date: 2026-05-06_

## Overview

Add a global `/stats` page to Scrollkeeper with word visualization, speaker stats, session activity, and a Claude Q&A panel. Extend the existing session page with a collapsible Stats & Insights section that reuses the same components scoped to a single session.

No new frontend dependencies. All word computation is pure Python; all visualization is pure JS/CSS.

---

## Architecture

### New routes in `web.py`

| Route | Method | Description |
|---|---|---|
| `/stats` | GET | Global stats page, computes across all session files at request time |
| `/ask` | POST | Accepts `{question, scope}`, runs `claude --permissive-prompt -p` subprocess, returns plain text |

### New/modified files

| File | Change |
|---|---|
| `web.py` | Add `/stats` and `/ask` routes; add `compute_stats()` and `build_context()` helpers |
| `web/templates/stats.html` | New global stats page template |
| `web/templates/session.html` | Add collapsible Stats & Insights section below AI Summary |
| `web/static/style.css` | Styles for word cloud, ranked list, speaker grid, Q&A panel, activity chart |

---

## Section 1: `/stats` Global Page Layout (top to bottom)

### Header strip
Four stat chips: total sessions · total lines · total unique speakers · date range (earliest → latest session).

### Word Visualization
- Toggle button group: **Cloud** | **Ranked** | **Speaker Grid**
- Stopword toggle (on by default): hides ~150 common English words
- Speaker filter chips (same style as session page): narrow word data to selected speakers
- Top 100 words computed server-side, embedded as a JSON blob in the page
- All three views render client-side from the same JSON — no extra requests on toggle
- For `/ask` context: if all transcripts exceed 100,000 characters, oldest sessions (by mtime) are dropped and a note is prepended to the context

### Speaker Leaderboard
Ranked list of all speakers sorted by total lines across all sessions. Each row: speaker name (in their color), total lines, total words, sessions appeared in.

### Session Activity
Pure-CSS bar chart, one bar per session ordered chronologically. Bar height proportional to line count. Gives an at-a-glance view of session length distribution over time.

### Ask Claude Panel
_(See Section 4)_

---

## Section 2: Session Page — Stats & Insights

A `<details>` block (collapsed by default) placed immediately below the existing AI Summary `<details>` block in `session.html`.

When expanded, renders:
- Word visualization (same three modes, scoped to this session)
- Per-speaker breakdown: lines, words, % of session
- Ask Claude panel pre-scoped to this session

---

## Section 3: Word Visualization

Server-side data shape (Python dict → JSON):
```json
{
  "word": {
    "total": 42,
    "by_speaker": {"Alice": 30, "Bob": 12}
  }
}
```

### Cloud mode
- Flex-wrap layout, words ordered by frequency
- Font-size: logarithmic scale from `0.75rem` (least) to `2.5rem` (most)
- Color: dominant speaker's color, or frequency-heat (red→blue) if no speaker filter active
- Slight random rotation (±8°) via inline `style` set once on render
- Clicking a word navigates to `/?q=<word>` (global search)

### Ranked list mode
- Sortable table: Word | Count | Bar
- Bar is a `<div>` with CSS `width` = `(count / max_count * 100)%`, colored with speaker palette or heat gradient
- Client-side sort on column header click

### Speaker grid mode
- Top 30 words after stopword filtering (rows) × all speakers (columns)
- Cell background opacity = `count / max_cell_count` for that word
- Speaker column headers use their color
- Reveals vocabulary ownership at a glance

### Stopword list
Hardcoded Python set of ~150 common English words (articles, prepositions, conjunctions, common verbs: the, a, an, is, are, was, were, i, you, we, they, it, in, on, at, to, of, and, or, but, so, that, this, have, had, do, did, be, been, with, for, not, no, yes, just, like, got, get, go, went, said, know, think, really, well, oh, yeah, okay, ...).

Toggling stopwords re-renders from the same JSON without a server round-trip.

---

## Section 4: Claude Q&A Panel

### UI
- Textarea for question input
- Scope dropdown: "All sessions" + each session filename (display title), defaulting to current session on session page or "All sessions" on `/stats`
- Submit button
- Answer div below (replaced on each submission via HTMX `hx-swap="innerHTML"`)
- Spinner shown while waiting (CSS animation on the answer div)
- Answer styled same as the existing `.summary-body` block

### Backend — `POST /ask`

Request body (form data): `question: str`, `scope: str` (either `"all"` or a filename).

Processing:
1. Load transcript text(s) based on scope
2. If total characters > 100,000: trim by dropping oldest sessions (by file mtime) until under limit; prepend note: `"[Context limited to most recent N sessions due to length]"`
3. Run subprocess: `claude --permissive-prompt -p "<context>\n\nAnswer this question about the transcript(s): <question>"`
4. Capture stdout, return as plain text response
5. On subprocess error: return a plain-text error message

No chat history — each question is independent. Previous answer replaced on new submission.

### Context format
```
=== Session: <title> (<filename>) ===
<raw transcript text>

=== Session: ... ===
...

Answer this question about the transcript(s): <question>
```

---

## Stats computation helper

New `compute_stats(files: list[Path]) -> dict` in `web.py`:

```
{
  "word_counts": {word: {"total": N, "by_speaker": {name: N}}},
  "speakers": {name: {"lines": N, "words": N, "sessions": N, "color": hex}},
  "sessions": [{"title": str, "filename": str, "lines": N, "date": str}],
  "totals": {"sessions": N, "lines": N, "speakers": N, "date_range": [str, str]}
}
```

- Words extracted by splitting on whitespace and stripping punctuation (`str.split()` + `re.sub`)
- Stopwords applied at render time (client-side toggle), not at compute time — full word data always sent
- Computed fresh on each page load (no file caching); acceptable for transcript sizes in this project

---

## Error handling

| Scenario | Behavior |
|---|---|
| No transcripts found | Stats page shows "No sessions yet" message |
| `claude` subprocess not found | `/ask` returns: "Claude CLI not available on this server." |
| Subprocess times out (>60s) | Return: "Request timed out. Try a more specific question or narrower scope." |
| Transcript file unreadable | Skip silently, continue with remaining files |
