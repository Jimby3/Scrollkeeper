# Lexicon Enrichment Design

**Goal:** Enrich the existing word/Lexicon stats (currently on `/stats` and duplicated inside `session.html`) with session scoping, arbitrary word search, a friendlier blocklist, and per-speaker "signature words" — using only data already computed locally. No new LLM calls, no new external data sources (the wiki-timeline and pacing-analysis ideas explored earlier were explicitly dropped from scope).

**Tech stack:** FastAPI + Jinja2 (`web.py`, `web/templates/`), vanilla JS (`web/static/`). No new dependencies.

---

## Architecture

The Lexicon section currently exists in two places with duplicated JS: the global `/stats` page (aggregated across all sessions) and an embedded copy inside `session.html` (scoped to one session). This design consolidates them into one implementation:

- `/stats` gains an optional `?session=<filename>` query parameter. When present, it computes stats for just that one file (reusing the existing `compute_stats([path])` call `session.html` already makes); when absent, it aggregates across all sessions as today.
- A scope `<select>` at the top of the Lexicon section lets the user switch between "All sessions" and any individual session — same list already built for the Ask panel's scope dropdown (`sessions_for_scope`). Changing it navigates to `/stats?session=X` (plain link/navigation, not htmx — this is an infrequent, whole-page-appropriate action, not worth the complexity of a partial swap).
- `session.html`'s embedded Lexicon block (cloud/ranked/grid JS, ~150 lines) is deleted. In its place, the collapsible "Stats & Insights" section links to `/stats?session=<this session>`.

This means all four cloud/ranked/grid/search/signature-words JS logic lives in exactly one place, driven by whatever `word_counts_json` the current page was rendered with.

---

## Components

### 1. Session scoping (described above)
No new backend logic — `stats_view` already has everything it needs via `compute_stats`; it just needs to accept the query param and pass the selected filename to the template for pre-selecting the dropdown.

### 2. Word search
`compute_stats` currently truncates to the top 100 words (`top_words = sorted(...)[:100]`) before building `word_counts_json`. At this project's scale (8 sessions, ~123k words total, low thousands of unique words) there's no reason to cap the JSON payload — remove the slice so the full dict ships to the client. Visual displays (cloud/ranked/grid) keep their own display-time limits (80/all/30) for readability; only the underlying data stops being truncated.

Add a text input above the cloud: on input, look up the word (case-insensitive, exact match) in the already-loaded `WORD_DATA`. Display: total count, and a per-speaker breakdown table (name, count, % of that word's total mentions — i.e. who dominates this word, not what fraction of their own talking it represents). If not found: "not said in this scope."

### 3. Richer blocklist
`wordblock.js`'s `WordBlocklist` API (`block`/`unblock`/`list`/`clear`, localStorage-backed) stays as-is — it's already shared between pages and there's no multi-user need for server-side persistence. Two additions:
- A manual "block a word" text input next to the search box, so a word doesn't need to be visible in a rendered list to blacklist it.
- The word-search result includes its own "block this word" button, wired to the same `WordBlocklist.block()`.

### 4. Speaker signature words
New section below the leaderboard: for each speaker, rank words by how disproportionately they say it relative to their overall share of total words spoken (e.g. `speaker_share_of_word / speaker_share_of_total_words`), surface their top 3-5. Pure client-side computation over `WORD_DATA` (which already has `by_speaker` counts) plus each speaker's total word count (already in `stats.speakers`). Skip words below a minimum total-count threshold (e.g. 3) to avoid one-off noise dominating.

---

## Data Flow

1. `GET /stats` (optionally `?session=X`) → `stats_view` picks either all session files or the one requested → `compute_stats(files)` → full (uncapped) `word_counts`, per-speaker totals, session list.
2. Template renders scope dropdown (selected = current scope), full `WORD_DATA` JSON, speaker totals JSON.
3. Client JS: existing cloud/ranked/grid render from `WORD_DATA` as today (now potentially scoped to one session). Search box and signature-words section read the same in-memory `WORD_DATA` — no additional requests.
4. Blocklist changes update `localStorage` and re-render affected views (already how it works today).

No new backend endpoints. No new files written to disk.

---

## Error Handling

- `?session=<bogus filename>` → fall back to "all sessions" (mirror the existing not-found handling pattern in `session_view`, which uses `Path(filename).name` to prevent traversal and checks `_is_session`).
- Word search for a term with no matches → show a clear "not found" state, not a blank panel.
- Signature-words ranking with very few total sessions/words (e.g. a brand-new session with almost no dialogue) → just show fewer or zero signature words rather than erroring; guard the minimum-count threshold.

---

## Testing / Verification

- Existing `tests/` cover transcript parsing/merging, not the web layer directly — no existing web test suite to extend formally; verify manually.
- Manual check: `/stats` with no param shows all-session aggregate identical to current behavior (regression check); `/stats?session=<file>` matches what `session.html`'s old embedded panel used to show for that file, confirming the consolidation didn't change numbers.
- Manual check: search a known word, confirm count matches what's visible in ranked view; search a nonsense string, confirm "not found."
- Manual check: block a word via the new text input, confirm it disappears from cloud/ranked/grid and persists on reload (localStorage).
- Manual check: signature words look sane for at least two speakers with distinct vocabulary.

---

## Scope Notes

- No new LLM/Claude calls anywhere in this feature.
- No changes to the wiki, wiki_sync.py, or Wiki.js integration — that idea was explored and explicitly dropped in favor of this narrower, data-already-available scope.
- No server-side persistence for the blocklist — localStorage remains sufficient for a single-user admin view.
- `session.html`'s embedded Lexicon panel is removed as part of this work (replaced with a link to the scoped `/stats` view) to eliminate duplicated JS — a targeted cleanup enabled directly by component 1.
