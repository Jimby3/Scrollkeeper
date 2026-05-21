#!/usr/bin/env python3
import argparse
import json
import logging
import re
import subprocess
import sys
from pathlib import Path

import requests
import tomli

log = logging.getLogger("wiki_sync")
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)-5s %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)

EXTRACT_PROMPT = """You are analysing a D&D/TTRPG session transcript. Extract all meaningfully-discussed named entities and return ONLY valid JSON — no explanation, no markdown fences.

Schema:
{
  "npcs": [
    {
      "name": "Full name",
      "aliases": ["nickname or title"],
      "role": "ally | enemy | neutral | unknown",
      "description": "2-3 sentences describing this NPC based on what was said",
      "quotes": ["memorable quote verbatim from transcript"],
      "session_notes": "1-2 sentences on what happened with this NPC this session"
    }
  ],
  "locations": [
    {
      "name": "Location name",
      "parent": "parent region/city or null",
      "description": "2-3 sentences",
      "session_notes": "1-2 sentences on what happened here this session"
    }
  ],
  "items": [
    {
      "name": "Item name",
      "description": "what it is and does",
      "holder": "who has it or null",
      "session_notes": "what happened with this item this session"
    }
  ],
  "factions": [
    {
      "name": "Faction name",
      "alignment": "good | evil | neutral | unknown",
      "description": "2-3 sentences",
      "session_notes": "what happened with this faction this session"
    }
  ]
}

Rules:
- Only include proper nouns that are meaningfully discussed (not "a door" or "the road")
- Player characters are NOT npcs — skip them
- If an entity has no meaningful description, still include it with what you know
- aliases array may be empty
- quotes array may be empty"""


def load_wiki_config() -> dict | None:
    """Return wiki config dict from config.toml, or None if wiki is not enabled."""
    config_path = Path("config.toml")
    if not config_path.exists():
        log.error("config.toml not found — run from the project root")
        return None
    with open(config_path, "rb") as f:
        cfg = tomli.load(f)
    wiki = cfg.get("wiki", {})
    if not wiki.get("enabled", False):
        log.info("Wiki sync disabled in config.toml")
        return None
    required = ["url", "api_key"]
    for key in required:
        if not wiki.get(key):
            log.error("config.toml [wiki] missing required key: %s", key)
            return None
    return wiki


def parse_json_from_output(text: str) -> dict:
    """Extract the first JSON object from Claude output, handling preamble text."""
    match = re.search(r"\{[\s\S]*\}", text)
    if not match:
        return {"npcs": [], "locations": [], "items": [], "factions": []}
    try:
        return json.loads(match.group())
    except json.JSONDecodeError:
        return {"npcs": [], "locations": [], "items": [], "factions": []}


def extract_entities(transcript_path: Path) -> dict:
    """Call Claude CLI to extract named entities from a session transcript."""
    try:
        text = transcript_path.read_text(encoding="utf-8")
    except OSError as e:
        log.error("Cannot read transcript %s: %s", transcript_path, e)
        return {"npcs": [], "locations": [], "items": [], "factions": []}

    try:
        result = subprocess.run(
            ["claude", "-p", EXTRACT_PROMPT],
            input=text,
            capture_output=True,
            text=True,
            timeout=120,
        )
    except (FileNotFoundError, subprocess.TimeoutExpired) as e:
        log.error("claude CLI failed: %s", e)
        return {"npcs": [], "locations": [], "items": [], "factions": []}

    if result.returncode != 0:
        log.error("claude exited %d: %s", result.returncode, result.stderr[:200])
        return {"npcs": [], "locations": [], "items": [], "factions": []}

    entities = parse_json_from_output(result.stdout)
    npc_count = len(entities.get("npcs", []))
    loc_count = len(entities.get("locations", []))
    log.info("Extracted %d NPCs, %d locations, %d items, %d factions",
             npc_count, loc_count,
             len(entities.get("items", [])), len(entities.get("factions", [])))
    return entities


_GQL_GET_PAGE = """
query GetPage($path: String!, $locale: String!) {
  pages {
    singleByPath(path: $path, locale: $locale) {
      id
      title
      content
    }
  }
}
"""

_GQL_CREATE_PAGE = """
mutation CreatePage($content: String!, $path: String!, $title: String!, $tags: [String]!) {
  pages {
    create(
      content: $content
      description: ""
      editor: "markdown"
      isPublished: true
      isPrivate: false
      locale: "en"
      path: $path
      tags: $tags
      title: $title
    ) {
      responseResult { succeeded errorCode message }
    }
  }
}
"""

_GQL_UPDATE_PAGE = """
mutation UpdatePage($id: Int!, $content: String!, $path: String!, $title: String!, $tags: [String]!) {
  pages {
    update(
      id: $id
      content: $content
      description: ""
      editor: "markdown"
      isPublished: true
      isPrivate: false
      locale: "en"
      path: $path
      tags: $tags
      title: $title
    ) {
      responseResult { succeeded errorCode message }
    }
  }
}
"""


class WikiClient:
    def __init__(self, url: str, api_key: str):
        self._endpoint = f"{url.rstrip('/')}/graphql"
        self._headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }

    def _gql(self, query: str, variables: dict) -> dict:
        resp = requests.post(
            self._endpoint,
            json={"query": query, "variables": variables},
            headers=self._headers,
            timeout=15,
        )
        resp.raise_for_status()
        return resp.json()

    def get_page(self, path: str) -> dict | None:
        """Return page dict {id, title, content} or None if not found."""
        try:
            data = self._gql(_GQL_GET_PAGE, {"path": path, "locale": "en"})
            return data["data"]["pages"]["singleByPath"]
        except Exception as e:
            log.warning("get_page(%s) failed: %s", path, e)
            return None

    def create_page(self, path: str, title: str, content: str, tags: list[str]) -> bool:
        try:
            data = self._gql(_GQL_CREATE_PAGE,
                             {"path": path, "title": title, "content": content, "tags": tags})
            result = data["data"]["pages"]["create"]["responseResult"]
            if not result["succeeded"]:
                log.error("create_page failed: %s (code %s)", result["message"], result["errorCode"])
            return bool(result["succeeded"])
        except Exception as e:
            log.error("create_page(%s) error: %s", path, e)
            return False

    def update_page(self, page_id: int, path: str, title: str, content: str, tags: list[str]) -> bool:
        try:
            data = self._gql(_GQL_UPDATE_PAGE,
                             {"id": page_id, "path": path, "title": title,
                              "content": content, "tags": tags})
            result = data["data"]["pages"]["update"]["responseResult"]
            if not result["succeeded"]:
                log.error("update_page failed: %s (code %s)", result["message"], result["errorCode"])
            return bool(result["succeeded"])
        except Exception as e:
            log.error("update_page(%s) error: %s", path, e)
            return False


def _session_link(session_filename: str, session_date: str, scrollkeeper_url: str) -> str:
    url = f"{scrollkeeper_url.rstrip('/')}/session/{session_filename}"
    return f"[{session_date}]({url})"


def render_new_page(entity_type: str, entity: dict, session_filename: str,
                    session_date: str, scrollkeeper_url: str) -> str:
    """Render a full wiki page for a newly-seen entity."""
    name = entity.get("name", "Unknown")
    description = entity.get("description", "")
    session_notes = entity.get("session_notes", "")
    link = _session_link(session_filename, session_date, scrollkeeper_url)

    if entity_type == "npc":
        aliases = ", ".join(entity.get("aliases", [])) or "—"
        role = entity.get("role", "unknown").capitalize()
        quotes_md = ""
        for q in entity.get("quotes", []):
            quotes_md += f"\n> {q}\n"
        return f"""# {name}

**Type:** NPC · {role}
**Aliases:** {aliases}

## About

{description}

## Sessions Mentioned

| Date | Transcript | Notes |
|---|---|---|
| {session_date} | {link} | {session_notes} |
{"" if not quotes_md else f"## Quotes{quotes_md}"}"""

    if entity_type == "location":
        parent = entity.get("parent") or "—"
        return f"""# {name}

**Type:** Location
**Region:** {parent}

## About

{description}

## Sessions Mentioned

| Date | Transcript | Notes |
|---|---|---|
| {session_date} | {link} | {session_notes} |"""

    if entity_type == "item":
        holder = entity.get("holder") or "—"
        return f"""# {name}

**Type:** Item
**Current Holder:** {holder}

## About

{description}

## Sessions Mentioned

| Date | Transcript | Notes |
|---|---|---|
| {session_date} | {link} | {session_notes} |"""

    if entity_type == "faction":
        alignment = entity.get("alignment", "unknown").capitalize()
        return f"""# {name}

**Type:** Faction
**Alignment:** {alignment}

## About

{description}

## Sessions Mentioned

| Date | Transcript | Notes |
|---|---|---|
| {session_date} | {link} | {session_notes} |"""

    return f"# {name}\n\n{description}"


def render_session_update(session_notes: str, session_filename: str,
                          session_date: str, scrollkeeper_url: str) -> str:
    """Render a short update block to append to an existing page."""
    link = _session_link(session_filename, session_date, scrollkeeper_url)
    return f"\n---\n*{session_date} · {link}*\n\n{session_notes}\n"


_ENTITY_TYPE_CONFIG = {
    "npc":      {"path_prefix": "npcs",      "tags": ["npc"]},
    "location": {"path_prefix": "locations", "tags": ["location"]},
    "item":     {"path_prefix": "items",     "tags": ["item"]},
    "faction":  {"path_prefix": "factions",  "tags": ["faction"]},
}


def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def upsert_entity(client: WikiClient, entity_type: str, entity: dict,
                  session_filename: str, session_date: str, scrollkeeper_url: str) -> None:
    cfg = _ENTITY_TYPE_CONFIG.get(entity_type)
    if not cfg:
        return
    name = entity.get("name", "").strip()
    if not name:
        return

    path = f"{cfg['path_prefix']}/{_slug(name)}"
    existing = client.get_page(path)

    if existing is None:
        content = render_new_page(entity_type, entity, session_filename,
                                  session_date, scrollkeeper_url)
        ok = client.create_page(path, name, content, cfg["tags"])
        log.info("%s page '%s': %s", "created" if ok else "FAILED to create", name, path)
    else:
        session_notes = entity.get("session_notes", "")
        update_block = render_session_update(session_notes, session_filename,
                                             session_date, scrollkeeper_url)
        new_content = existing["content"] + update_block
        ok = client.update_page(existing["id"], path, name, new_content, cfg["tags"])
        log.info("%s page '%s': %s", "updated" if ok else "FAILED to update", name, path)


def sync_session(transcript_path: Path, wiki_cfg: dict) -> None:
    client = WikiClient(wiki_cfg["url"], wiki_cfg["api_key"])
    scrollkeeper_url = wiki_cfg.get("scrollkeeper_url", "")
    session_filename = transcript_path.name
    session_date = session_filename[:10] if len(session_filename) >= 10 else "unknown"

    entities = extract_entities(transcript_path)

    type_map = [("npc", "npcs"), ("location", "locations"),
                ("item", "items"), ("faction", "factions")]
    for entity_type, key in type_map:
        for entity in entities.get(key, []):
            upsert_entity(client, entity_type, entity, session_filename,
                          session_date, scrollkeeper_url)


def main() -> None:
    parser = argparse.ArgumentParser(description="Sync session transcript entities to Wiki.js")
    parser.add_argument("transcript", help="Path to the session transcript file")
    args = parser.parse_args()

    wiki_cfg = load_wiki_config()
    if not wiki_cfg:
        sys.exit(0)

    sync_session(Path(args.transcript), wiki_cfg)


if __name__ == "__main__":
    main()
