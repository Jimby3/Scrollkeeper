# Wiki Knowledge Base Expansion Design

**Goal:** Turn the existing Wiki.js site into a richer campaign knowledge base that keeps canonical campaign facts in the wiki, adds per-session pages, and enriches people, places, items, factions, quests, and clues from transcript evidence.

**Architecture:** Keep Wiki.js as the persistent source of truth for curated campaign canon. Use `populate_wiki.py` to seed and refresh canonical pages from the existing notes, then extend `wiki_sync.py` so each session transcript is distilled into structured facts that update the live wiki without overwriting manual edits. Add date-based session pages and treat transcript-derived notes as evidence that accumulates under the relevant canonical pages.

**Tech Stack:** Wiki.js 2.x, Docker Compose, Python, Claude CLI, Wiki.js GraphQL API, Markdown.

---

## Current State

The wiki already has a working information hierarchy:

- Home page with a campaign summary and quick reference
- Index pages for NPCs, Locations, Factions, Items, and Sessions
- Canonical pages for major figures and places like The Admiral, Dredge, Monmerg, and Heart of the Abyss
- A bootstrap script (`populate_wiki.py`) that seeds the wiki from curated campaign notes

The transcript sync path currently extracts NPCs, locations, items, and factions only. That is enough for basic recall, but it does not yet capture quests, clues, or session-level summaries.

---

## Proposed Shape

### Canonical pages

Canonical pages remain the long-term truth for stable campaign facts:

- NPCs
- Locations
- Factions
- Items
- Quests / clues

These pages should be updated with new evidence, but not rewritten from scratch on each session.

### Session pages

Each transcript gets a date-based session page, such as `sessions/2026-05-20`. That page should contain:

- short session summary
- major events
- new facts discovered
- notable quotes
- links to any NPC, location, item, faction, quest, or clue pages touched that session

### Wiki bootstrap

`populate_wiki.py` stays a seed script for the curated campaign canon. It is the place to keep long-form, human-authored background knowledge that already exists in the wiki notes.

---

## Data Flow

1. A session transcript is saved.
2. `wiki_sync.py` asks Claude for structured JSON.
3. Claude returns both entity data and session-level data.
4. The script looks up the existing wiki page for each entity.
5. If the page exists, the script appends a dated session note block and updates summary sections when needed.
6. If the page does not exist, the script creates it from the canonical template for that entity type.
7. The session page for that date is created or refreshed with a summary and links.

Transcript extraction should treat the wiki as prior context, not as a blank slate. The existing wiki canon is the reference point for names, relationships, and current campaign state.

---

## Error Handling and Safety

- If Claude extraction fails, the session still completes and the transcript is preserved.
- If the wiki API is unavailable, the sync should log the failure and leave existing content untouched.
- Manual wiki edits must not be overwritten wholesale.
- Updates should be idempotent so re-running sync for the same transcript does not duplicate the same session entry.
- Date-based session page slugs should stay stable so links from NPC and location pages remain durable.

---

## Testing Strategy

The test surface should cover:

- JSON parsing from Claude output
- extraction of new session-level fields
- rendering of canonical pages for each entity type
- rendering of session pages
- upsert behavior for create vs update
- idempotent session-note appends
- slug generation for date-based session pages

The existing wiki pages should be treated as a regression target: the new sync logic must enrich them without breaking the current categories or the curated home page.

---

## Scope Notes

This design intentionally does not replace Wiki.js with markdown files or a separate CMS. The live wiki remains the user-facing system, and the new work focuses on feeding it better structure and better session summaries.
