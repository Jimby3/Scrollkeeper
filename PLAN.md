# Scrollkeeper — Improvement Backlog

Work through these in order. Each item is self-contained unless noted.

---

## ~~1. GPU support~~ ✅
**Effort:** tiny | **Impact:** high

Add `device = "cpu"` (default) to `config.toml`. When set to `"cuda"`, pass it through to `WhisperModel(model_name, device=..., compute_type=...)`. Transcription is the main bottleneck — GPU cuts it 5-10x.

---

## ~~2. Custom vocabulary / initial prompt~~ ✅
**Effort:** small | **Impact:** high

Add `whisper_prompt` to config — a string listing character names, place names, spell names, campaign-specific words. Pass it as `initial_prompt=` to `model.transcribe(...)`. Whisper uses it to bias toward those tokens. Single biggest accuracy win for D&D.

Example config:
```toml
whisper_prompt = "Theron, Mira, Valdris, Stormhaven, Fireball, Eldritch Blast, Dungeon Master"
```

---

## ~~3. `/transcript` command~~ ✅
**Effort:** small | **Impact:** medium

New slash command `/transcript` that uploads the current session's live transcript file to the channel on demand — same file-attach approach as `post_transcript`. Useful mid-session to check what was captured so far.

---

## ~~4. Memory leak — flush transcribed PCM~~ ✅
**Effort:** medium | **Impact:** high (for long sessions)

`TimedSink._pcm` accumulates raw PCM for all users for the entire session. A 4-hour session with 5 players can hit several GB. After `transcribe_chunk` advances `byte_offsets`, the audio before the offset is no longer needed. Trim `_pcm[user_id]` to only keep audio from the last offset forward, adjusting `_offsets` accordingly.

---

## 5. Google Drive integration
**Effort:** small-medium | **Impact:** high

Two things wired up with the same Drive auth:

**Transcript output** — after `/record stop`, upload the finished transcript to a configured Drive folder so the whole group can access it.

**Vocab from notes** — at session start, read a notes file (or folder) from Drive and append its contents to `whisper_prompt`. No fancy extraction — just paste in the relevant terms and Whisper picks them up. The group's existing notes already have the right names.

Add to config:
```toml
google_drive_folder_id = "YOUR_FOLDER_ID"   # transcripts uploaded here
google_drive_notes_file_id = "YOUR_FILE_ID" # notes read from here at session start (optional)
google_service_account_json = "./service_account.json"
```

Uses a service account JSON key (one-time setup).

---

## ~~6. Session tagging~~ ✅
**Effort:** small | **Impact:** medium

Add `campaign` and `session_number` to config. Include them in the transcript filename and header line. Keeps transcripts organized across a long campaign.

Example output filename: `Stormhaven_S04_2026-05-06_session.txt`
Example header written at session start: `# Stormhaven — Session 4 — 2026-05-06`

---

## ~~7. Multi-session daily file~~ ✅
**Effort:** small | **Impact:** medium

When a session stops and then restarts the same day, append to the same daily transcript instead of making a new timestamped file. Use a daily filename `YYYY-MM-DD_session.txt` as the canonical output; keep the per-session file as the live scratch file.

---

## ~~8. Post-session AI summary~~ ✅
**Effort:** medium | **Impact:** very high

After `/record stop`, send the transcript to an LLM (Claude or OpenAI) and post a bullet summary to the channel:
- Key plot developments
- Decisions made
- Notable combat / skill checks
- Loot / rewards
- Funny moments

Add `ai_summary = false` to config. Uses `claude -p` CLI (no separate API key needed).

---

## ~~9. `/recap` command~~ ✅
**Effort:** medium | **Impact:** high

`/recap [session_number]` — reads the specified session's transcript (or the most recent one), sends it to the LLM, and posts a "Previously on…" style summary. Useful at the start of each session.

Depends on: item 8 (shares the LLM integration code).

---

## 11. Stats page & Claude Q&A
**Effort:** medium | **Impact:** high

Global `/stats` page with word visualization (cloud / ranked list / speaker-grid), speaker leaderboard, session activity chart, and a Claude Q&A panel. The Q&A panel also appears on individual session pages in a collapsible Stats & Insights section, scoped to that session by default with a dropdown to widen to all sessions.

Implementation plan: `docs/superpowers/plans/2026-05-06-stats-page.md`
Spec: `docs/superpowers/specs/2026-05-06-stats-page-design.md`

---

## 10. Web UI
**Effort:** large | **Impact:** medium

Simple local FastAPI + HTML page to browse and search past transcripts. Features:
- List all sessions by campaign/date
- Full-text search across sessions ("which session did we fight the lich?")
- Per-session transcript view with speaker highlighting

Run alongside the bot with `python web.py`. No auth needed — local only.
